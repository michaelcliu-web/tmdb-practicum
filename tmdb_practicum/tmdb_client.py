"""The only module that talks to the TMDB API over HTTP.

Everything else receives plain dicts or Movie objects, so the rest of the code
can be tested without a network and the API details live in one place.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path
from typing import Callable

import requests
from dotenv import load_dotenv

from . import config

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class TMDBError(Exception):
    """Something went wrong talking to TMDB."""


class TMDBAuthError(TMDBError):
    """The API token is missing or rejected."""


class TMDBClient:
    def __init__(
        self,
        token: str,
        *,
        session: requests.Session | None = None,
        base_url: str = config.BASE_URL,
        language: str = config.LANGUAGE,
        timeout: float = config.REQUEST_TIMEOUT_SECONDS,
        max_retries: int = config.MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,  # injectable so tests don't actually wait
    ) -> None:
        self._session = session or requests.Session()  # one session = reused connections
        self._session.headers.update(
            {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        )
        self._base_url = base_url
        self._language = language
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep
        self._count_lock = threading.Lock()  # requests run in parallel threads
        self.request_count = 0

    @classmethod
    def from_env(cls, env_file: Path | None = None, **kwargs) -> TMDBClient:
        """Create a client using TMDB_TOKEN from the environment or a .env file."""
        load_dotenv(env_file or Path.cwd() / ".env")
        token = os.getenv("TMDB_TOKEN", "").strip()
        if not token:
            raise TMDBAuthError(
                "TMDB_TOKEN is not set. Copy .env.example to .env and paste your "
                "TMDB API Read Access Token."
            )
        return cls(token, **kwargs)

    # ----- Endpoints -----

    def discover_movies(
        self,
        *,
        year: int,
        page: int = 1,
        min_votes: int = 0,
        sort_by: str = config.POOL_SORT,
    ) -> dict:
        """One page (20 results) of movies first released in `year`."""
        return self._get(
            "/discover/movie",
            {
                "primary_release_year": year,
                "sort_by": sort_by,
                "vote_count.gte": min_votes,
                "include_adult": "false",
                "include_video": "false",
                "page": page,
            },
        )

    # ----- HTTP plumbing -----

    def _get(self, path: str, params: dict) -> dict:
        """GET with retries for rate limits, server errors and network failures."""
        url = f"{self._base_url}{path}"
        params = {"language": self._language, **params}

        for attempt in range(self._max_retries + 1):
            with self._count_lock:
                self.request_count += 1
            try:
                response = self._session.get(url, params=params, timeout=self._timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self._max_retries:
                    raise TMDBError(f"Network error calling {path}: {exc}") from exc
                self._wait(attempt, None, reason=type(exc).__name__)
                continue

            if response.status_code == 401:
                raise TMDBAuthError(
                    "TMDB rejected the token (401). Check TMDB_TOKEN in .env: it must be "
                    "the long 'API Read Access Token', not the short API key."
                )
            if response.status_code in RETRYABLE_STATUS and attempt < self._max_retries:
                self._wait(attempt, response.headers.get("Retry-After"),
                           reason=f"HTTP {response.status_code}")
                continue
            if not response.ok:
                raise TMDBError(f"TMDB returned HTTP {response.status_code} for {path}")
            return response.json()

        raise TMDBError(f"Gave up on {path} after {self._max_retries} retries")  # unreachable

    def _wait(self, attempt: int, retry_after: str | None, *, reason: str) -> None:
        """Back off before retrying: honour TMDB's Retry-After, else 0.5s, 1s, 2s..."""
        try:
            delay = float(retry_after) if retry_after else 0.5 * 2**attempt
        except ValueError:
            delay = 0.5 * 2**attempt
        logger.warning("%s from TMDB; retrying in %.1fs", reason, delay)
        self._sleep(delay)
