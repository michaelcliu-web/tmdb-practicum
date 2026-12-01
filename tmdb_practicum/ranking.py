"""Step 2a: decide which movies are "best".

The ranking is a strategy: anything with a `rank(movies) -> RankingResult` method
can replace BayesianRanker without changes elsewhere. Pure logic, no network.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field
from typing import Protocol, Sequence

from . import config
from .models import Movie


@dataclass(frozen=True)
class RankedMovie:
    """A movie with its position and score in the "best" ranking."""

    rank: int  # 1 = best
    movie: Movie
    score: float  # full precision; round only for display


@dataclass(frozen=True)
class RankingResult:
    method: str
    ranked: list[RankedMovie]  # the whole pool, best first
    parameters: dict = field(default_factory=dict)  # saved in the run report

    def top(self, n: int) -> list[RankedMovie]:
        return self.ranked[:n]


class Ranker(Protocol):
    def rank(self, movies: Sequence[Movie]) -> RankingResult: ...


class BayesianRanker:
    """score = (v / (v + m)) * R  +  (m / (v + m)) * C

    R = the movie's average rating, v = its vote count,
    C = simple mean rating of the pool (each movie counts once; vote counts
        already decide how much each movie is trusted),
    m = the `prior_percentile` of the pool's vote counts.

    Computed over the whole pool, including below_vote_floor movies, so the
    scores describe exactly the movies being ranked.
    """

    method = "bayesian_average"

    def __init__(self, prior_percentile: float = config.BAYES_PRIOR_PERCENTILE) -> None:
        if not 0 <= prior_percentile <= 100:
            raise ValueError(f"prior_percentile must be between 0 and 100, got {prior_percentile}")
        self.prior_percentile = prior_percentile

    def rank(self, movies: Sequence[Movie]) -> RankingResult:
        if not movies:
            return RankingResult(self.method, [], {"prior_percentile": self.prior_percentile})

        c = statistics.fmean(m.vote_average for m in movies)
        m = percentile([mv.vote_count for mv in movies], self.prior_percentile)

        scored = [(self.score(mv, c, m), mv) for mv in movies]
        # Ties: more votes first, then title, then id, so output is stable across runs
        scored.sort(key=lambda s: (-s[0], -s[1].vote_count, s[1].title.casefold(), s[1].id))

        ranked = [RankedMovie(rank=i, movie=mv, score=s) for i, (s, mv) in enumerate(scored, 1)]
        return RankingResult(
            self.method,
            ranked,
            {"prior_percentile": self.prior_percentile, "C": round(c, 4), "m": round(m, 1)},
        )

    @staticmethod
    def score(movie: Movie, c: float, m: float) -> float:
        v = movie.vote_count
        if v + m == 0:  # unreachable in practice: every pooled movie has >= 1 vote
            return c
        return (v / (v + m)) * movie.vote_average + (m / (v + m)) * c


def percentile(values: Sequence[float], p: float) -> float:
    """The p-th percentile (0-100) with linear interpolation, like NumPy's default.

    Works for a single value, unlike statistics.quantiles (needs 2+), which
    matters for years like 1874 that have one rated movie.
    """
    if not values:
        raise ValueError("percentile of an empty sequence")
    ordered = sorted(values)
    position = (len(ordered) - 1) * p / 100
    lower, upper = math.floor(position), math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
