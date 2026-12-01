"""Tests for step 1 (candidate pool). Uses a fake client, so no network or token needed."""

import datetime
import logging

import pytest

from tmdb_practicum.pool import NoMoviesFoundError, fetch_candidate_pool, validate_year


class FakeDiscoverClient:
    """Behaves like TMDB discover: filters by min_votes, sorts most-voted first, 20 per page.

    `vote_counts[i]` is the vote count of movie id i.
    """

    def __init__(self, vote_counts, repeat_on_later_pages=()):
        self.movies = [{"id": i, "title": f"Movie {i}", "vote_count": v, "vote_average": 7.0}
                       for i, v in enumerate(vote_counts)]
        self.repeat_on_later_pages = repeat_on_later_pages
        self.requests: list[tuple[int, int]] = []  # (min_votes, page)

    def discover_movies(self, *, year, page, min_votes):
        self.requests.append((min_votes, page))
        matching = sorted((m for m in self.movies if m["vote_count"] >= min_votes),
                          key=lambda m: -m["vote_count"])
        results = matching[(page - 1) * 20: page * 20]
        if page > 1:  # simulate TMDB repeating a movie from an earlier page
            results += [m for m in self.movies if m["id"] in self.repeat_on_later_pages]
        return {"page": page, "total_pages": max(1, -(-len(matching) // 20)), "results": results}


def votes(*counts):
    return list(counts)


# ----- Rule 1: normal years -----

def test_fetches_only_the_pages_needed_for_the_pool():
    client = FakeDiscoverClient([10_000 - i for i in range(5_000)])  # 250 pages exist
    pool = fetch_candidate_pool(client, 2023, pool_size=200)
    assert len(pool) == 200
    assert sorted(p for _, p in client.requests) == list(range(1, 11))  # 200 / 20 = 10 pages


def test_stops_at_the_last_page_when_fewer_movies_than_pool_size():
    client = FakeDiscoverClient([1_000] * 45)  # 3 pages
    pool = fetch_candidate_pool(client, 1975, pool_size=200)
    assert len(pool) == 45
    assert sorted(p for _, p in client.requests) == [1, 2, 3]


def test_keeps_most_voted_first_across_parallel_pages():
    pool = fetch_candidate_pool(FakeDiscoverClient([100 + i for i in range(100)]), 2023)
    counts = [m.vote_count for m in pool]
    assert counts == sorted(counts, reverse=True)


def test_removes_movies_repeated_across_pages():
    client = FakeDiscoverClient([1_000 - i for i in range(60)], repeat_on_later_pages={0, 1})
    ids = [m.id for m in fetch_candidate_pool(client, 2023)]
    assert len(ids) == len(set(ids)) == 60


def test_normal_year_never_uses_the_fallback_or_flags_anything():
    client = FakeDiscoverClient([500] * 30 + [5] * 30)
    pool = fetch_candidate_pool(client, 2023, min_votes=50)
    assert {mv for mv, _ in client.requests} == {50}
    assert not any(m.below_vote_floor for m in pool)


# ----- Rule 2: sparse year, so top up and flag -----

def test_sparse_year_is_filled_to_top_n_and_only_added_movies_are_flagged(caplog):
    client = FakeDiscoverClient(votes(265, 141, 88, 40, 30, 20, 12, 9, 8, 7, 6, 5, 3))
    with caplog.at_level(logging.WARNING):
        pool = fetch_candidate_pool(client, 1888, min_votes=50, top_n=10)

    assert len(pool) == 10
    assert [m.vote_count for m in pool] == [265, 141, 88, 40, 30, 20, 12, 9, 8, 7]
    assert [m.below_vote_floor for m in pool] == [False] * 3 + [True] * 7
    assert "added 7 lower-vote movies" in caplog.text


def test_fallback_skips_movies_with_zero_votes():
    client = FakeDiscoverClient(votes(80, 4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
    pool = fetch_candidate_pool(client, 2027, min_votes=50, top_n=10)
    assert [m.vote_count for m in pool] == [80, 4]


# ----- Rule 3: still short, so use what exists -----

def test_fewer_than_top_n_movies_overall_returns_what_exists(caplog):
    client = FakeDiscoverClient(votes(265, 141, 88, 12, 3))  # like 1888: 5 movies total
    with caplog.at_level(logging.WARNING):
        pool = fetch_candidate_pool(client, 1888, min_votes=50, top_n=10)

    assert len(pool) == 5
    assert [m.below_vote_floor for m in pool] == [False, False, False, True, True]
    assert "the top list will have 5 instead of 10" in caplog.text


# ----- Rule 4: nothing rated -----

def test_raises_when_no_movie_has_any_votes():
    with pytest.raises(NoMoviesFoundError, match="No rated movies"):
        fetch_candidate_pool(FakeDiscoverClient(votes(0, 0, 0)), 2027)


def test_raises_when_the_year_has_no_movies():
    with pytest.raises(NoMoviesFoundError):
        fetch_candidate_pool(FakeDiscoverClient([]), 1880)


# ----- Year validation -----

@pytest.mark.parametrize("year", [1874, 2023, datetime.date.today().year + 1])
def test_accepts_valid_years(year):
    assert validate_year(year) == year


@pytest.mark.parametrize("year", [1800, 1873, datetime.date.today().year + 2])
def test_rejects_impossible_years(year):
    with pytest.raises(ValueError):
        validate_year(year)
