"""Domain objects shared by every module. Nothing here knows about HTTP or CSV."""

from __future__ import annotations

from dataclasses import dataclass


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
