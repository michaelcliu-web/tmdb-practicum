"""Domain objects shared by every module. Nothing here knows about HTTP or CSV."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class IssueCode(str, Enum):
    """Every edge case the program reports. Stable codes, so scripts can check for them."""

    # Warnings: results were produced, but with a caveat
    FALLBACK_USED = "FALLBACK_USED"  # rule 2: lower-vote movies added to fill the top list
    FEWER_THAN_TOP_N = "FEWER_THAN_TOP_N"  # rule 3: fewer than TOP_N rated movies exist
    NO_RATED_MOVIES = "NO_RATED_MOVIES"  # rule 4: the year has no rated movies at all
    # Errors: no results could be produced
    INVALID_YEAR = "INVALID_YEAR"
    AUTH_FAILED = "AUTH_FAILED"
    API_ERROR = "API_ERROR"
    OUTPUT_ERROR = "OUTPUT_ERROR"  # results computed but a file couldn't be written


class Severity(str, Enum):
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True)
class Issue:
    """One edge case, as data, so it can be saved alongside the CSVs (not just logged)."""

    code: IssueCode
    severity: Severity
    message: str


@dataclass(frozen=True)
class Movie:
    """A movie as returned by TMDB's list endpoints (no keywords or credits yet)."""

    id: int
    title: str
    original_title: str
    release_date: str  # "YYYY-MM-DD", or "" if unknown
    vote_average: float  # 0-10
    vote_count: int
    popularity: float
    genre_ids: tuple[int, ...]
    original_language: str
    # True if the movie has fewer votes than MIN_VOTES and was only included to fill
    # the top list for a sparse year. Carried through to the CSV so readers can see it.
    below_vote_floor: bool = False

    @classmethod
    def from_tmdb(cls, data: dict) -> Movie:
        """Build a Movie from one item of a TMDB `results` list, tolerating missing fields."""
        return cls(
            id=data["id"],
            title=data.get("title") or data.get("original_title") or "",
            original_title=data.get("original_title") or "",
            release_date=data.get("release_date") or "",
            vote_average=float(data.get("vote_average") or 0.0),
            vote_count=int(data.get("vote_count") or 0),
            popularity=float(data.get("popularity") or 0.0),
            genre_ids=tuple(data.get("genre_ids") or ()),
            original_language=data.get("original_language") or "",
        )


@dataclass(frozen=True)
class PoolResult:
    """The candidate pool plus everything needed to explain how it was built."""

    year: int
    movies: list[Movie]
    min_votes: int
    qualified_count: int  # movies that met min_votes before any fallback
    issues: list[Issue] = field(default_factory=list)

    @property
    def fallback_count(self) -> int:
        return sum(m.below_vote_floor for m in self.movies)
