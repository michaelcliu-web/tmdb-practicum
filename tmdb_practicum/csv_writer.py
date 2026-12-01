"""The only module that knows about CSV files.

Layout of top_movies_<year>.csv ("long" format): one row per movie per sort order,
grouped by order, with a `sort_order` and `position` column.
  - Stays a valid table: loads straight into Excel or pandas, filter by sort_order.
  - A new sort order just adds rows; the columns never change.
  - Cost: each movie's details repeat once per order (3 x 10 = 30 rows).

Columns are a list of (header, getter) pairs, so adding one is a one-line change.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Callable, Sequence

from .similarity import FEATURES, SimilarMovie
from .sorting import SortedRow

TOP_MOVIE_COLUMNS: list[tuple[str, Callable[[SortedRow], object]]] = [
    ("sort_order", lambda r: r.sort_order),
    ("position", lambda r: r.position),  # place within this sort order
    ("best_rank", lambda r: r.ranked_movie.rank),  # place in the "best" ranking
    ("title", lambda r: r.ranked_movie.movie.title),  # always the original title
    ("title_sort_key", lambda r: r.title_sort_key),  # what the title orders compared
    ("vote_count", lambda r: r.ranked_movie.movie.vote_count),
    ("vote_average", lambda r: r.ranked_movie.movie.vote_average),
    ("bayesian_score", lambda r: round(r.ranked_movie.score, 4)),
    ("release_date", lambda r: r.ranked_movie.movie.release_date),
    ("below_vote_floor", lambda r: r.ranked_movie.movie.below_vote_floor),
    ("tmdb_id", lambda r: r.ranked_movie.movie.id),
]


def _similar_columns() -> list[tuple[str, Callable[[SimilarMovie], object]]]:
    """CSV 2 columns. One score column per feature and one "shared" column per feature
    that has names to list, generated from the FEATURES registry, so a new feature
    gets its columns automatically. Lists are joined with "|"."""
    columns: list[tuple[str, Callable[[SimilarMovie], object]]] = [
        ("source_best_rank", lambda r: r.source_rank),
        ("source_title", lambda r: r.source.title),
        ("source_tmdb_id", lambda r: r.source.id),
        ("similar_rank", lambda r: r.rank),
        ("similar_title", lambda r: r.movie.title),
        ("similar_tmdb_id", lambda r: r.movie.id),
        ("similar_release_date", lambda r: r.movie.release_date),
        ("similarity", lambda r: round(r.similarity, 4)),
    ]
    for name in FEATURES:
        columns.append((f"{name}_score", lambda r, n=name: round(r.components.get(n, 0.0), 4)))
    for name, feature in FEATURES.items():
        if feature.shared:
            columns.append((f"shared_{name}", lambda r, n=name: "|".join(r.shared.get(n, []))))
    columns += [
        ("similar_vote_average", lambda r: r.movie.vote_average),
        ("similar_vote_count", lambda r: r.movie.vote_count),
    ]
    return columns


SIMILAR_COLUMNS = _similar_columns()


def write_top_movies(rows: Sequence[SortedRow], year: int, output_dir: Path) -> Path:
    """Write CSV 1 and return its path."""
    return write_csv(output_dir / f"top_movies_{year}.csv", TOP_MOVIE_COLUMNS, rows)


def write_similar_movies(rows: Sequence[SimilarMovie], year: int, output_dir: Path) -> Path:
    """Write CSV 2 (3 similar movies per top movie) and return its path."""
    return write_csv(output_dir / f"similar_movies_{year}.csv", SIMILAR_COLUMNS, rows)


def write_csv(path: Path, columns, rows) -> Path:
    """Write rows using (header, getter) columns.

    Writes to a temporary file first and then renames it, so a crash mid-write
    never leaves a half-written CSV that looks complete.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", newline="", encoding="utf-8") as f:  # newline="": csv handles line endings
        writer = csv.writer(f)
        writer.writerow([header for header, _ in columns])
        for row in rows:
            writer.writerow([get(row) for _, get in columns])
    temp.replace(path)
    return path
