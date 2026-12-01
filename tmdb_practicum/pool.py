"""Step 1: gather the candidate pool, i.e. the year's most-voted movies.

Ranking happens later, in Python. This module only decides *which* movies are
worth ranking and fetches them as cheaply as possible.

Rules:
  1. Fetch up to `pool_size` movies with at least `min_votes` votes, most-voted first.
  2. If fewer than `top_n` qualify, top up with the next most-voted movies that have
     at least FALLBACK_MIN_VOTES, and flag those with `below_vote_floor=True`.
  3. If there are still fewer than `top_n`, return what exists and warn.
  4. If there are none at all, raise NoMoviesFoundError.
"""

from __future__ import annotations

import dataclasses
import datetime
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, Protocol

from . import config
from .models import Movie

logger = logging.getLogger(__name__)


class DiscoverClient(Protocol):
    """Anything with a discover_movies method: the real TMDBClient or a test fake."""

    def discover_movies(self, *, year: int, page: int, min_votes: int) -> dict: ...


class NoMoviesFoundError(Exception):
    """The requested year has no rated movies on TMDB."""


def validate_year(year: int) -> int:
    """Reject years TMDB can't have data for, with a readable message."""
    latest = datetime.date.today().year + 1
    if not config.MIN_YEAR <= year <= latest:
        raise ValueError(f"Year must be between {config.MIN_YEAR} and {latest}, got {year}.")
    return year


def fetch_candidate_pool(
    client: DiscoverClient,
    year: int,
    *,
    pool_size: int = config.POOL_SIZE,
    min_votes: int = config.MIN_VOTES,
    top_n: int = config.TOP_N,
    max_workers: int = config.MAX_WORKERS,
) -> list[Movie]:
    """Return up to `pool_size` movies from `year`, most-voted first (see module rules)."""
    # Rule 1: the normal path
    movies = _fetch_pages(client, year, min_votes, pool_size, max_workers)

    # Rule 2: sparse year, so top up to top_n with lower-vote movies
    if len(movies) < top_n and min_votes > config.FALLBACK_MIN_VOTES:
        qualified = len(movies)
        extras = _fetch_pages(client, year, config.FALLBACK_MIN_VOTES, top_n * 2, max_workers)
        already = {m.id for m in movies}
        fill = [m for m in extras if m.id not in already][: top_n - qualified]
        movies += [dataclasses.replace(m, below_vote_floor=True) for m in fill]
        if fill:
            logger.warning(
                "Only %d movies from %d have %d+ votes; added %d lower-vote movies "
                "(marked below_vote_floor) to fill the top %d.",
                qualified, year, min_votes, len(fill), top_n,
            )

    # Rule 4: nothing rated at all
    if not movies:
        raise NoMoviesFoundError(
            f"No rated movies first released in {year} on TMDB "
            f"(none have even {config.FALLBACK_MIN_VOTES} vote)."
        )

    # Rule 3: still short, so use what exists
    if len(movies) < top_n:
        logger.warning(
            "Only %d rated movies from %d exist on TMDB; the top list will have %d instead of %d.",
            len(movies), year, len(movies), top_n,
        )
    return movies


def _fetch_pages(
    client: DiscoverClient, year: int, min_votes: int, limit: int, max_workers: int
) -> list[Movie]:
    """Fetch up to `limit` movies, most-voted first.

    Gets page 1 to learn how many pages exist, then only the pages still needed,
    in parallel, so a sparse year never requests empty pages.
    """
    first_page = client.discover_movies(year=year, page=1, min_votes=min_votes)

    pages_wanted = math.ceil(limit / config.TMDB_PAGE_SIZE)
    last_page = min(first_page.get("total_pages", 1), pages_wanted, config.TMDB_MAX_PAGE)

    pages = [first_page]
    if last_page > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            # map() returns results in page order, so vote_count order is kept
            pages += pool.map(
                lambda page: client.discover_movies(year=year, page=page, min_votes=min_votes),
                range(2, last_page + 1),
            )

    movies = _dedupe(Movie.from_tmdb(item) for page in pages for item in page.get("results", []))
    return movies[:limit]


def _dedupe(movies: Iterable[Movie]) -> list[Movie]:
    """Drop repeats by ID, keeping the first (highest-ranked) occurrence.

    TMDB can repeat a movie across pages when vote counts tie or change mid-fetch.
    """
    seen: set[int] = set()
    unique = []
    for movie in movies:
        if movie.id not in seen:
            seen.add(movie.id)
            unique.append(movie)
    return unique
