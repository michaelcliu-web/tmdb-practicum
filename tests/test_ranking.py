"""Tests for the "best" ranking (pure logic, no network)."""

import pytest

from tmdb_practicum.models import Movie
from tmdb_practicum.ranking import BayesianRanker, percentile


def movie(id, avg, votes, title=None, flagged=False):
    return Movie(id=id, title=title or f"Movie {id}", original_title="", release_date="",
                 vote_average=avg, vote_count=votes, popularity=0.0, genre_ids=(),
                 original_language="en", below_vote_floor=flagged)


# ----- percentile helper -----

@pytest.mark.parametrize("values, p, expected", [
    ([7], 50, 7),                 # one value (like 1874) works, unlike statistics.quantiles
    ([1, 2, 3], 50, 2),           # odd count: the middle value
    ([1, 2, 3, 4], 50, 2.5),      # even count: interpolate between the middle two
    ([10, 20, 30, 40, 50], 25, 20),
    ([5, 1, 9], 0, 1),            # unsorted input; 0 = minimum
    ([5, 1, 9], 100, 9),          # 100 = maximum
])
def test_percentile(values, p, expected):
    assert percentile(values, p) == pytest.approx(expected)


def test_percentile_of_nothing_raises():
    with pytest.raises(ValueError):
        percentile([], 50)


# ----- the score itself -----

def test_score_matches_hand_calculation():
    # Oppenheimer in 2023: R=8.021, v=13023, C=6.86, m=1329
    score = BayesianRanker.score(movie(1, 8.021, 13023), c=6.86, m=1329)
    expected = (13023 / 14352) * 8.021 + (1329 / 14352) * 6.86
    assert score == pytest.approx(expected)
    assert score == pytest.approx(7.913, abs=0.001)


def test_parameters_are_mean_rating_and_median_votes():
    pool = [movie(1, 6.0, 100), movie(2, 7.0, 300), movie(3, 8.0, 200)]
    params = BayesianRanker().rank(pool).parameters
    assert params["C"] == pytest.approx(7.0)   # simple mean, not vote-weighted
    assert params["m"] == pytest.approx(200)   # median vote count
    assert params["prior_percentile"] == 50


# ----- the behaviour we chose it for -----

def test_few_votes_cannot_beat_a_well_supported_rating():
    # The real 1950 problem: a 64-vote film rated 8.4 above Sunset Boulevard (8.3, 3119 votes)
    pool = [movie(1, 8.4, 64, "King of the Neighborhood"),
            movie(2, 8.3, 3119, "Sunset Boulevard")] + [movie(10 + i, 6.9, 93) for i in range(20)]
    top = BayesianRanker().rank(pool).top(2)
    assert [r.movie.title for r in top] == ["Sunset Boulevard", "King of the Neighborhood"]


def test_same_rating_more_votes_ranks_higher():
    pool = [movie(1, 8.3, 526, "Radical"), movie(2, 8.3, 9626, "Spider-Verse"),
            movie(3, 6.0, 1000)]
    assert BayesianRanker().rank(pool).ranked[0].movie.title == "Spider-Verse"


def test_higher_percentile_is_stricter_about_vote_counts():
    pool = [movie(1, 9.0, 60), movie(2, 8.0, 5000)] + [movie(10 + i, 6.5, 50 + i * 100)
                                                      for i in range(30)]
    lenient = BayesianRanker(prior_percentile=0).rank(pool).parameters["m"]
    strict = BayesianRanker(prior_percentile=90).rank(pool).parameters["m"]
    assert strict > lenient


# ----- edge cases -----

def test_empty_pool_gives_empty_ranking():
    result = BayesianRanker().rank([])
    assert result.ranked == [] and result.top(10) == []


def test_single_movie_scores_its_own_rating():
    # 1874: one movie, so C = its rating and the score equals its rating
    result = BayesianRanker().rank([movie(1, 6.4, 150, "Passage of Venus")])
    assert result.ranked[0].rank == 1
    assert result.ranked[0].score == pytest.approx(6.4)


def test_ties_break_by_votes_then_title_then_id():
    pool = [movie(3, 7.0, 100, "Beta"), movie(2, 7.0, 100, "alpha"),
            movie(1, 7.0, 500, "Zeta"), movie(4, 7.0, 100, "Alpha")]
    ranked = BayesianRanker().rank(pool).ranked
    # all scores equal 7.0; Zeta has most votes; "alpha"/"Alpha" tie on title (case-insensitive) -> id
    assert [r.movie.id for r in ranked] == [1, 2, 4, 3]
    assert [r.rank for r in ranked] == [1, 2, 3, 4]


def test_flag_survives_ranking():
    pool = [movie(1, 7.9, 2121), movie(2, 6.3, 34, flagged=True)]
    flags = {r.movie.id: r.movie.below_vote_floor for r in BayesianRanker().rank(pool).ranked}
    assert flags == {1: False, 2: True}


@pytest.mark.parametrize("bad", [-1, 101, 150])
def test_invalid_percentile_is_rejected(bad):
    with pytest.raises(ValueError, match="between 0 and 100"):
        BayesianRanker(prior_percentile=bad)
