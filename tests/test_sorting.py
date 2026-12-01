"""Tests for the three sort orders and article handling (pure logic, no network)."""

import itertools

import pytest

from tmdb_practicum.models import Movie
from tmdb_practicum.ranking import RankedMovie
from tmdb_practicum.sorting import (
    SORT_ORDERS,
    apply_sort_orders,
    build_article_pattern,
    sort_by_title,
    sort_by_title_ignoring_articles,
    sort_by_votes,
    strip_leading_article,
    title_sort_key,
)

EN = build_article_pattern(["the", "a", "an"])
_ids = itertools.count(1)


def ranked(title, votes=100, id=None, rank=1):
    id = id if id is not None else next(_ids)
    movie = Movie(id=id, title=title, original_title=title, release_date="2000-01-01",
                  vote_average=7.0, vote_count=votes, popularity=0.0, genre_ids=(),
                  original_language="en")
    return RankedMovie(rank=rank, movie=movie, score=7.0)


def titles(rows):
    return [r.movie.title for r in rows]


# ----- the regex -----

@pytest.mark.parametrize("title, expected", [
    ("the batman", "batman"),
    ("a quiet place", "quiet place"),
    ("an officer and a spy", "officer and a spy"),
    ("theory of everything", "theory of everything"),   # "the" is part of a word
    ("annabelle", "annabelle"),                          # "an" is part of a word
    ("a.i. artificial intelligence", "a.i. artificial intelligence"),  # no space after "a"
    ("raiders of the lost ark", "raiders of the lost ark"),            # not at the start
    ("the a-team", "a-team"),                            # stripped only once
    ("the", "the"),                                      # never strip a whole title
])
def test_strip_leading_article(title, expected):
    assert strip_leading_article(title, EN) == expected


def test_pattern_is_case_insensitive():
    assert strip_leading_article("THE BATMAN", EN) == "BATMAN"


def test_new_article_needs_no_code_change():
    with_french = build_article_pattern(["the", "a", "an", "le"])
    assert strip_leading_article("le samouraï", with_french) == "samouraï"
    assert strip_leading_article("le samouraï", EN) == "le samouraï"


# ----- title sort keys -----

@pytest.mark.parametrize("title, full_key, no_article_key", [
    ("The Super Mario Bros. Movie", "the super mario bros. movie", "super mario bros. movie"),
    ("10 Cloverfield Lane", "cloverfield lane", "cloverfield lane"),
    ("2001: A Space Odyssey", "a space odyssey", "space odyssey"),
    ("Guardians of the Galaxy Vol. 3", "guardians of the galaxy vol.", "guardians of the galaxy vol."),
    ("Who Framed Roger Rabbit?", "who framed roger rabbit?", "who framed roger rabbit?"),
])
def test_title_sort_key_text(title, full_key, no_article_key):
    assert title_sort_key(title, ignore_articles=False, pattern=EN).text == full_key
    assert title_sort_key(title, ignore_articles=True, pattern=EN).text == no_article_key


def test_number_only_titles_are_flagged_with_their_value():
    key = title_sort_key("1917", ignore_articles=True, pattern=EN)
    assert key.numeric_only and key.number == 1917 and key.text == "1917"


# ----- the three orders -----

def test_by_votes_is_highest_first_with_title_tiebreak():
    movies = [ranked("B", 100), ranked("A", 100), ranked("C", 900)]
    assert titles(sort_by_votes(movies)) == ["C", "A", "B"]


def test_by_title_keeps_articles_and_ignores_case():
    movies = [ranked("Zodiac"), ranked("the Batman"), ranked("Avatar"), ranked("THE ABYSS")]
    assert titles(sort_by_title(movies)) == ["Avatar", "THE ABYSS", "the Batman", "Zodiac"]


def test_ignoring_articles_moves_titles_to_their_main_word():
    movies = [ranked("The Super Mario Bros. Movie"), ranked("Oppenheimer"),
              ranked("A Quiet Place"), ranked("Barbie"), ranked("Theory of Everything")]
    assert titles(sort_by_title_ignoring_articles(movies)) == [
        "Barbie", "Oppenheimer", "A Quiet Place", "The Super Mario Bros. Movie",
        "Theory of Everything"]


def test_numbers_are_ignored_when_a_title_has_letters():
    movies = [ranked("Zoolander"), ranked("10 Cloverfield Lane"), ranked("Avatar")]
    assert titles(sort_by_title(movies)) == ["Avatar", "10 Cloverfield Lane", "Zoolander"]


def test_sequels_stay_in_order_via_full_title_tiebreak():
    movies = [ranked("Guardians of the Galaxy Vol. 3"), ranked("Guardians of the Galaxy Vol. 2")]
    assert titles(sort_by_title(movies)) == ["Guardians of the Galaxy Vol. 2",
                                             "Guardians of the Galaxy Vol. 3"]


@pytest.mark.parametrize("sort", [sort_by_title, sort_by_title_ignoring_articles])
def test_number_only_titles_go_last_in_numeric_order(sort):
    movies = [ranked("2012"), ranked("Zodiac"), ranked("300"), ranked("1917"), ranked("Avatar")]
    assert titles(sort(movies)) == ["Avatar", "Zodiac", "300", "1917", "2012"]


# ----- running every order -----

def test_apply_sort_orders_gives_every_order_the_same_movies():
    top = [ranked("The Batman", 500, rank=1), ranked("Avatar", 900, rank=2),
           ranked("1917", 700, rank=3)]
    rows = apply_sort_orders(top)

    assert len(rows) == len(SORT_ORDERS) * len(top)
    by_order = {}
    for row in rows:
        by_order.setdefault(row.sort_order, []).append(row)
    assert list(by_order) == list(SORT_ORDERS)
    for order_rows in by_order.values():
        assert sorted(r.ranked_movie.movie.id for r in order_rows) == sorted(r.movie.id for r in top)
        assert [r.position for r in order_rows] == [1, 2, 3]


def test_rows_carry_the_sort_key_that_was_compared():
    rows = apply_sort_orders([ranked("The Batman"), ranked("Avatar")])
    keys = {(r.sort_order, r.ranked_movie.movie.title): r.title_sort_key for r in rows}
    assert keys[("by_title", "The Batman")] == "the batman"
    assert keys[("by_title_ignoring_articles", "The Batman")] == "batman"
    assert keys[("by_votes", "The Batman")] == ""   # votes order doesn't compare titles


def test_empty_input_gives_no_rows():
    assert apply_sort_orders([]) == []
