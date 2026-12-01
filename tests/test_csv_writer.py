"""Tests for CSV 1 (top movies in three sort orders)."""

import csv

from tmdb_practicum.csv_writer import TOP_MOVIE_COLUMNS, write_top_movies
from tmdb_practicum.models import Movie
from tmdb_practicum.ranking import RankedMovie
from tmdb_practicum.sorting import SORT_ORDERS, apply_sort_orders


def ranked(id, title, votes, rank, flagged=False):
    movie = Movie(id=id, title=title, original_title=title, release_date="2023-07-19",
                  vote_average=8.0, vote_count=votes, popularity=1.0, genre_ids=(18,),
                  original_language="en", below_vote_floor=flagged)
    return RankedMovie(rank=rank, movie=movie, score=7.912345678)


TOP = [ranked(1, "Oppenheimer", 13023, 2), ranked(2, "The Super Mario Bros. Movie", 11369, 9),
       ranked(3, 'Crouching Tiger, "Hidden" Dragon', 50, 1, flagged=True)]


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_writes_one_row_per_movie_per_sort_order(tmp_path):
    path = write_top_movies(apply_sort_orders(TOP), 2023, tmp_path)
    rows = read(path)

    assert path.name == "top_movies_2023.csv"
    assert list(rows[0]) == [h for h, _ in TOP_MOVIE_COLUMNS]
    assert len(rows) == len(SORT_ORDERS) * len(TOP)
    assert [r["sort_order"] for r in rows[::len(TOP)]] == list(SORT_ORDERS)


def test_rows_keep_original_title_and_show_sort_key(tmp_path):
    rows = read(write_top_movies(apply_sort_orders(TOP), 2023, tmp_path))
    mario = next(r for r in rows if r["sort_order"] == "by_title_ignoring_articles"
                 and r["tmdb_id"] == "2")
    assert mario["title"] == "The Super Mario Bros. Movie"
    assert mario["title_sort_key"] == "super mario bros. movie"
    assert mario["best_rank"] == "9"


def test_commas_and_quotes_in_titles_survive(tmp_path):
    rows = read(write_top_movies(apply_sort_orders(TOP), 2023, tmp_path))
    assert 'Crouching Tiger, "Hidden" Dragon' in {r["title"] for r in rows}


def test_flag_and_rounded_score_are_written(tmp_path):
    rows = read(write_top_movies(apply_sort_orders(TOP), 2023, tmp_path))
    flags = {r["tmdb_id"]: r["below_vote_floor"] for r in rows}
    assert flags == {"1": "False", "2": "False", "3": "True"}
    assert rows[0]["bayesian_score"] == "7.9123"


def test_no_temporary_file_left_behind(tmp_path):
    write_top_movies(apply_sort_orders(TOP), 2023, tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["top_movies_2023.csv"]
