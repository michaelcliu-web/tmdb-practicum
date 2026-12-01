"""Tests for similar-movie search and scoring. Fake client, no network."""

import csv

import pytest

from tmdb_practicum.csv_writer import SIMILAR_COLUMNS, write_similar_movies
from tmdb_practicum.models import IssueCode, Movie, MovieDetails
from tmdb_practicum.ranking import RankedMovie
from tmdb_practicum.similarity import (
    FEATURES,
    ScoringContext,
    build_idf,
    candidate_ids,
    find_similar_movies,
    jaccard,
    keyword_coverage,
    validate_weights,
    year_closeness,
)

DRAMA, HISTORY, WAR, COMEDY, DOC = 18, 36, 10752, 35, 99


def details(id, title="M", year=2020, genres=(), keywords=(), cast=(), directors=(), votes=1000):
    return MovieDetails(id=id, title=title, release_date=f"{year}-01-01", vote_average=7.0,
                        vote_count=votes, genres=tuple((g, f"g{g}") for g in genres),
                        keywords=tuple((k, f"kw{k}") for k in keywords),
                        cast=tuple((c, f"actor{c}") for c in cast),
                        directors=tuple((d, f"director{d}") for d in directors))


def summary(id, genres=(), votes=1000):
    return {"id": id, "title": f"Movie {id}", "genre_ids": list(genres), "vote_count": votes}


CTX = ScoringContext(idf={1: 4.0, 2: 1.0, 3: 1.0}, ignored_keywords=frozenset(), year_window=20)


# ----- building blocks -----

def test_jaccard():
    assert jaccard({1, 2, 3}, {2, 3, 4}) == pytest.approx(0.5)
    assert jaccard(set(), set()) == 0.0  # no division by zero


def test_idf_makes_rare_keywords_weigh_more():
    idf = build_idf({1: 5, 2: 5000}, total_movies=10000)
    assert idf[1] > idf[2] > 0


def test_sharing_a_rare_keyword_beats_sharing_a_common_one():
    source = details(1, keywords=(1, 2, 3))  # keyword 1 is rare (idf 4)
    shares_rare = details(2, keywords=(1,))
    shares_common = details(3, keywords=(2,))
    assert keyword_coverage(source, shares_rare, CTX) == pytest.approx(4 / 6)
    assert keyword_coverage(source, shares_common, CTX) == pytest.approx(1 / 6)


def test_keyword_coverage_without_source_keywords_is_zero():
    assert keyword_coverage(details(1), details(2, keywords=(1,)), CTX) == 0.0


def test_ignored_keywords_are_skipped():
    ctx = ScoringContext(idf={1: 1.0, 2: 1.0}, ignored_keywords=frozenset({"kw2"}), year_window=20)
    source, cand = details(1, keywords=(1, 2)), details(2, keywords=(2,))
    assert keyword_coverage(source, cand, ctx) == 0.0


@pytest.mark.parametrize("a, b, expected", [(2020, 2020, 1.0), (2020, 2010, 0.5),
                                            (2020, 1990, 0.0), (2020, None, 0.0)])
def test_year_closeness(a, b, expected):
    cand = details(2, year=b) if b else MovieDetails(2, "M", "", 7.0, 1, (), (), (), ())
    assert year_closeness(details(1, year=a), cand, CTX) == pytest.approx(expected)


# ----- weights -----

def test_weights_are_normalized():
    assert validate_weights({"keywords": 3, "genres": 1}) == {"keywords": 0.75, "genres": 0.25}


@pytest.mark.parametrize("bad, message", [({"genre": 1}, "Unknown"),
                                          ({"keywords": -1}, "negative"),
                                          ({"keywords": 0}, "above 0")])
def test_invalid_weights_are_rejected(bad, message):
    with pytest.raises(ValueError, match=message):
        validate_weights(bad)


def test_every_feature_scores_between_0_and_1():
    a = details(1, 2000, (DRAMA, WAR), (1, 2), (10, 11), (99,))
    b = details(2, 2004, (DRAMA,), (1,), (10,), (99,))
    for feature in FEATURES.values():
        assert 0.0 <= feature.score(a, b, CTX) <= 1.0


# ----- candidates -----

def test_candidates_exclude_source_and_top_movies_and_dedupe():
    results = [summary(1), summary(2), summary(4), summary(3), summary(3)]
    assert candidate_ids(results, exclude_ids={1, 2}) == [3, 4]


def test_genre_only_match_is_still_compared_and_can_win():
    # The old pre-score shortlist dropped this case: a sequel found only by genre lost
    # its spot to weaker keyword matches. Now every candidate is fully scored.
    source = details(1, "Vol. 3", 2023, (DRAMA, WAR), (100,), (7, 8), (9,))
    sequel = details(2, "Vol. 1", 2014, (DRAMA, WAR), (), (7, 8), (9,))     # no shared keyword
    weak = [details(10 + i, f"Weak {i}", 1990, (DOC,), (100,)) for i in range(15)]
    client = FakeClient([source, sequel, *weak], {100: 30})
    result = find_similar_movies([ranked(source, 1)], client, per_movie=1, max_workers=1)
    assert result.results[0].movie.title == "Vol. 1"
    assert result.parameters["candidates_compared"] == 16


# ----- full pipeline with a fake client -----

class FakeClient:
    """Details by id; keyword counts; discover returns movies matching any keyword / all genres."""

    def __init__(self, movies, keyword_counts, total=10_000):
        self.movies = {m.id: m for m in movies}
        self.keyword_counts = keyword_counts
        self.total = total
        self.searches = []

    def get_movie_details(self, movie_id):
        return self.movies[movie_id]

    def count_movies(self, *, min_votes=0, with_keywords=None):
        return self.keyword_counts.get(int(with_keywords), 0) if with_keywords else self.total

    def discover_by_features(self, *, with_keywords=None, with_genres=None, min_votes=0):
        self.searches.append((with_keywords, with_genres))
        if with_keywords:
            wanted = {int(k) for k in with_keywords.split("|")}
            hits = [m for m in self.movies.values() if wanted & {k for k, _ in m.keywords}]
        elif "|" in with_genres:  # any genre
            wanted = {int(g) for g in with_genres.split("|")}
            hits = [m for m in self.movies.values() if wanted & {g for g, _ in m.genres}]
        else:  # all genres
            wanted = {int(g) for g in with_genres.split(",")}
            hits = [m for m in self.movies.values() if wanted <= {g for g, _ in m.genres}]
        return {"results": [summary(m.id, [g for g, _ in m.genres], m.vote_count) for m in hits]}


def ranked(m, rank):
    return RankedMovie(rank=rank, movie=Movie.from_tmdb({"id": m.id, "title": m.title}), score=7.0)


OPPENHEIMER = details(1, "Oppenheimer", 2023, (DRAMA, HISTORY), (100, 101, 102), (7, 8), (525,))
BARBIE = details(2, "Barbie", 2023, (COMEDY,), (200,), (30,), (40,))
DUNKIRK = details(10, "Dunkirk", 2017, (DRAMA, HISTORY, WAR), (100, 101), (7,), (525,))
IMITATION = details(11, "The Imitation Game", 2014, (DRAMA, HISTORY), (101,), (), ())
COMMON = details(12, "Shares a generic tag", 1997, (DRAMA,), (102,), (), ())
COMEDY_1 = details(20, "Comedy One", 2022, (COMEDY,), (200,), (), ())
COUNTS = {100: 30, 101: 60, 102: 5000, 200: 50}  # 102 is generic


def run(**kwargs):
    client = FakeClient([OPPENHEIMER, BARBIE, DUNKIRK, IMITATION, COMMON, COMEDY_1], COUNTS)
    top = [ranked(OPPENHEIMER, 1), ranked(BARBIE, 2)]
    return client, find_similar_movies(top, client, max_workers=1, **kwargs)


def test_pipeline_finds_and_orders_similar_movies():
    _, result = run(per_movie=3)
    by_source = {}
    for r in result.results:
        by_source.setdefault(r.source.title, []).append(r.movie.title)
    assert by_source["Oppenheimer"][0] == "Dunkirk"            # keywords + genres + director
    assert by_source["Oppenheimer"][1] == "The Imitation Game"
    assert "Barbie" not in by_source["Oppenheimer"]             # another top movie: excluded
    assert by_source["Barbie"] == ["Comedy One"]


def test_search_uses_the_rarest_keywords_first():
    client, _ = run(search_keywords=2)
    keyword_searches = [k for k, _ in client.searches if k]
    assert keyword_searches[0] == "100|101"                     # 102 is too common to search with


def test_keywords_only_the_source_has_are_not_searched_or_scored():
    lonely = details(4, "Lonely", 2023, (DRAMA,), (300, 100))  # 300 is on this movie only
    client = FakeClient([lonely, DUNKIRK], {300: 1, 100: 30})
    result = find_similar_movies([ranked(lonely, 1)], client, max_workers=1)
    assert [k for k, _ in client.searches if k] == ["100"]
    # Dunkirk shares keyword 100, the only shareable one, so full keyword credit
    assert result.results[0].components["keywords"] == pytest.approx(1.0)


def test_too_few_similar_movies_is_reported():
    _, result = run(per_movie=3)
    codes = [i.code for i in result.issues]
    assert codes == [IssueCode.FEWER_SIMILAR_THAN_K]            # Barbie found only 1
    assert "Barbie" in result.issues[0].message


def test_source_without_keywords_is_reported_and_still_searched_by_genre():
    no_kw = details(3, "Quiet Film", 2023, (DRAMA, HISTORY))
    client = FakeClient([no_kw, DUNKIRK, IMITATION], {100: 30, 101: 60})
    result = find_similar_movies([ranked(no_kw, 1)], client, per_movie=2, max_workers=1)
    assert IssueCode.NO_KEYWORDS in [i.code for i in result.issues]
    assert {r.movie.title for r in result.results} == {"Dunkirk", "The Imitation Game"}


def test_unusual_genre_mix_without_keywords_falls_back_to_any_genre():
    odd = details(5, "Odd Film", 2023, (DOC, WAR, COMEDY))     # no other movie has all three
    war_doc = details(30, "War Doc", 2010, (DOC, WAR))
    comedy = details(31, "A Comedy", 2015, (COMEDY,))
    drama = details(32, "Unrelated Drama", 2015, (DRAMA,))
    client = FakeClient([odd, war_doc, comedy, drama], {})
    result = find_similar_movies([ranked(odd, 1)], client, per_movie=3, max_workers=1)

    assert [r.movie.title for r in result.results] == ["War Doc", "A Comedy"]  # 2 of 3 genres first
    assert ("|" in client.searches[-1][1])                                     # relaxed search ran
    assert result.parameters["relaxed_genre_search"] == ["Odd Film"]
    assert IssueCode.FEWER_SIMILAR_THAN_K in [i.code for i in result.issues]   # still honest: only 2


def test_no_fallback_when_enough_candidates():
    client, result = run(per_movie=1)
    assert not any(g and "|" in g for _, g in client.searches)
    assert result.parameters["relaxed_genre_search"] == []


def test_results_explain_themselves():
    _, result = run()
    top_match = result.results[0]
    assert top_match.shared["director"] == ["director525"]
    assert top_match.shared["keywords"][0] == "kw100"            # rarest shared keyword first
    assert set(top_match.components) == set(FEATURES)
    assert 0 < top_match.similarity <= 1
    assert result.parameters["weights"]["keywords"] == pytest.approx(0.45)


def test_empty_top_list_gives_empty_run():
    result = find_similar_movies([], FakeClient([], {}))
    assert result.results == [] and result.issues == []


# ----- CSV 2 -----

def test_similar_csv_round_trip(tmp_path):
    _, result = run()
    path = write_similar_movies(result.results, 2023, tmp_path)
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    assert path.name == "similar_movies_2023.csv"
    assert list(rows[0]) == [h for h, _ in SIMILAR_COLUMNS]
    assert {"keywords_score", "genres_score", "shared_keywords", "shared_director"} <= set(rows[0])
    dunkirk = rows[0]
    assert (dunkirk["source_title"], dunkirk["similar_title"]) == ("Oppenheimer", "Dunkirk")
    assert dunkirk["shared_keywords"] == "kw100|kw101"
