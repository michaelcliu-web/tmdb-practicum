"""Tests for the HTTP client's error handling, using a fake session (no network)."""

import pytest
import requests

from tmdb_practicum.tmdb_client import TMDBAuthError, TMDBClient, TMDBError


class FakeResponse:
    def __init__(self, status_code, body=None, headers=None):
        self.status_code = status_code
        self._body = body or {}
        self.headers = headers or {}
        self.ok = status_code < 400

    def json(self):
        return self._body


class FakeSession:
    """Returns the queued responses in order and records each request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def make_client(*responses):
    session = FakeSession(*responses)
    waits = []
    client = TMDBClient("fake-token", session=session, sleep=waits.append,
                        max_requests_per_second=None)
    return client, session, waits


def test_sends_token_and_discover_filters():
    client, session, _ = make_client(FakeResponse(200, {"results": []}))
    client.discover_movies(year=2023, page=2, min_votes=50)

    assert session.headers["Authorization"] == "Bearer fake-token"
    url, params = session.calls[0]
    assert url.endswith("/discover/movie")
    assert params["primary_release_year"] == 2023
    assert params["sort_by"] == "vote_count.desc"
    assert params["vote_count.gte"] == 50
    assert params["page"] == 2
    assert params["include_adult"] == "false"


def test_bad_token_raises_auth_error_without_retrying():
    client, session, _ = make_client(FakeResponse(401))
    with pytest.raises(TMDBAuthError):
        client.discover_movies(year=2023)
    assert len(session.calls) == 1


def test_rate_limit_waits_for_retry_after_then_succeeds():
    client, session, waits = make_client(
        FakeResponse(429, headers={"Retry-After": "2"}),
        FakeResponse(200, {"results": [{"id": 1}]}),
    )
    assert client.discover_movies(year=2023)["results"] == [{"id": 1}]
    assert waits == [2.0]
    assert client.request_count == 2


def test_network_errors_are_retried_with_backoff():
    client, _, waits = make_client(
        requests.ConnectionError("down"),
        requests.Timeout("slow"),
        FakeResponse(200, {"results": []}),
    )
    client.discover_movies(year=2023)
    assert waits == [0.5, 1.0]


def test_gives_up_after_max_retries():
    client, session, _ = make_client(*[FakeResponse(503)] * 4)
    with pytest.raises(TMDBError):
        client.discover_movies(year=2023)
    assert len(session.calls) == 4  # 1 attempt + 3 retries


def test_details_are_bundled_trimmed_and_cached():
    body = {"id": 872585, "title": "Oppenheimer", "release_date": "2023-07-19",
            "genres": [{"id": 18, "name": "Drama"}],
            "keywords": {"keywords": [{"id": 1815, "name": "atomic bomb"}]},
            "credits": {"cast": [{"id": 3, "name": "C", "order": 2},
                                 {"id": 2037, "name": "Cillian Murphy", "order": 0}],
                        "crew": [{"id": 525, "name": "Christopher Nolan", "job": "Director"},
                                 {"id": 9, "name": "X", "job": "Editor"}]}}
    client, session, _ = make_client(FakeResponse(200, body))

    first = client.get_movie_details(872585)
    second = client.get_movie_details(872585)

    assert first is second and len(session.calls) == 1  # second call came from the cache
    assert session.calls[0][1]["append_to_response"] == "keywords,credits"
    assert first.cast[0] == (2037, "Cillian Murphy")     # billing order, not list order
    assert first.directors == ((525, "Christopher Nolan"),)
    assert first.keywords == ((1815, "atomic bomb"),) and first.year == 2023


def test_keyword_counts_are_cached():
    client, session, _ = make_client(FakeResponse(200, {"total_results": 42}))
    assert client.count_movies(min_votes=100, with_keywords="1815") == 42
    assert client.count_movies(min_votes=100, with_keywords="1815") == 42
    assert len(session.calls) == 1


def test_throttle_spaces_out_requests():
    session = FakeSession(*[FakeResponse(200, {"results": []})] * 3)
    waits, now = [], [0.0]
    client = TMDBClient("t", session=session, max_requests_per_second=10,
                        sleep=waits.append, clock=lambda: now[0])
    for _ in range(3):
        client.discover_movies(year=2023)
    assert waits == pytest.approx([0.1, 0.2])  # 2nd and 3rd requests wait for their slot


def test_missing_token_gives_helpful_error(tmp_path, monkeypatch):
    monkeypatch.delenv("TMDB_TOKEN", raising=False)
    with pytest.raises(TMDBAuthError, match="TMDB_TOKEN is not set"):
        TMDBClient.from_env(env_file=tmp_path / "missing.env")
