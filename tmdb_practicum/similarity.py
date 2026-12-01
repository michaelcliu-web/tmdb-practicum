"""Step 3: for each top movie, find similar movies, using our own definition of
"similar" (TMDB's similar/recommendations endpoints are not used).

Phase A, gather (parallel, cached, ~300 API calls):
  1. Details (genres, keywords, top cast, directors) for each top movie.
  2. How common each of their keywords is across TMDB, for IDF weights.
  3. Per source, two discover searches across all years:
       - its SEARCH_KEYWORDS rarest keywords that other movies share (any of them)
       - all of its genres
  4. Cheap pre-score on the list results; keep SHORTLIST_SIZE per source.
  5. Details for every shortlisted candidate.
Phase B, score (pure Python):
  6. Weighted sum of feature scores (FEATURES registry, SIMILARITY_WEIGHTS).
  7. Keep the top SIMILAR_PER_MOVIE per source.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Callable, Mapping, Protocol, Sequence

from . import config
from .models import Issue, IssueCode, Movie, MovieDetails, Severity
from .parallel import parallel_map
from .ranking import RankedMovie

logger = logging.getLogger(__name__)


class SimilarityClient(Protocol):
    def get_movie_details(self, movie_id: int) -> MovieDetails: ...
    def count_movies(self, *, min_votes: int = 0, with_keywords: str | None = None) -> int: ...
    def discover_by_features(self, *, with_keywords: str | None = None,
                             with_genres: str | None = None, min_votes: int = 0) -> dict: ...


# ----- Building blocks (each returns 0-1) -----

def jaccard(a: set, b: set) -> float:
    """Shared items / all items. Two empty sets share nothing, so 0 (no division by zero)."""
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def build_idf(doc_counts: Mapping[int, int], total_movies: int) -> dict[int, float]:
    """Inverse document frequency: rare keywords weigh more.

    idf = log((N + 1) / (df + 1)) + 1, smoothed so that a keyword on every movie
    still counts a little and an unseen keyword (df = 0) doesn't divide by zero.
    """
    return {k: math.log((total_movies + 1) / (df + 1)) + 1 for k, df in doc_counts.items()}


def keyword_ids(movie: MovieDetails, ignored: frozenset[str]) -> set[int]:
    return {kid for kid, name in movie.keywords if name.casefold() not in ignored}


@dataclass(frozen=True)
class ScoringContext:
    idf: Mapping[int, float]
    ignored_keywords: frozenset[str]
    year_window: int
    # Keywords too rare to be shared (on fewer than MIN_KEYWORD_MOVIES movies)
    unshareable: frozenset[int] = frozenset()


def keyword_coverage(source: MovieDetails, candidate: MovieDetails, ctx: ScoringContext) -> float:
    """IDF-weighted share of the source's shareable keywords that the candidate also has.

    Sharing a rare keyword ("atomic bomb test") counts far more than a generic one
    ("biography"). Measured against the source, which is the question being asked
    ("what is similar to X?"), and it only needs IDF for the source's keywords.
    Keywords no other movie has are left out: they can't be matched, so they would
    only lower every candidate's score equally.
    """
    src = keyword_ids(source, ctx.ignored_keywords) - ctx.unshareable
    if not src:
        return 0.0
    shared = src & keyword_ids(candidate, ctx.ignored_keywords)
    weight = lambda k: ctx.idf.get(k, 1.0)
    return sum(weight(k) for k in shared) / sum(weight(k) for k in src)


def year_closeness(source: MovieDetails, candidate: MovieDetails, ctx: ScoringContext) -> float:
    """1 for the same year, falling linearly to 0 at `year_window` years apart."""
    if source.year is None or candidate.year is None:
        return 0.0
    return max(0.0, 1 - abs(source.year - candidate.year) / ctx.year_window)


def _ids(items) -> set[int]:
    return {i for i, _ in items}


def _shared_names(a, b) -> list[str]:
    b_ids = _ids(b)
    return [name for i, name in a if i in b_ids]


def _shared_keywords(source, candidate, ctx) -> list[str]:
    """Shared keywords, most distinctive first."""
    shared = keyword_ids(source, ctx.ignored_keywords) & keyword_ids(candidate, ctx.ignored_keywords)
    names = dict(source.keywords)
    return [names[k] for k in sorted(shared, key=lambda k: (-ctx.idf.get(k, 1.0), names[k]))]


# ----- Feature registry -----

@dataclass(frozen=True)
class Feature:
    name: str
    score: Callable[[MovieDetails, MovieDetails, ScoringContext], float]
    # Names of what both movies share, for the CSV (None: nothing to list)
    shared: Callable[[MovieDetails, MovieDetails, ScoringContext], list[str]] | None = None


FEATURES: dict[str, Feature] = {f.name: f for f in (
    Feature("keywords", keyword_coverage, _shared_keywords),
    Feature("genres", lambda s, c, _: jaccard(_ids(s.genres), _ids(c.genres)),
            lambda s, c, _: _shared_names(s.genres, c.genres)),
    Feature("cast", lambda s, c, _: jaccard(_ids(s.cast), _ids(c.cast)),
            lambda s, c, _: _shared_names(s.cast, c.cast)),
    Feature("director", lambda s, c, _: jaccard(_ids(s.directors), _ids(c.directors)),
            lambda s, c, _: _shared_names(s.directors, c.directors)),
    Feature("year", year_closeness),
)}


def validate_weights(weights: Mapping[str, float]) -> dict[str, float]:
    """Check names and values, then scale so the weights add up to 1."""
    unknown = set(weights) - set(FEATURES)
    if unknown:
        raise ValueError(f"Unknown similarity feature(s) {sorted(unknown)}; "
                         f"known: {sorted(FEATURES)}")
    if any(w < 0 for w in weights.values()):
        raise ValueError("Similarity weights can't be negative")
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("At least one similarity weight must be above 0")
    return {name: w / total for name, w in weights.items()}


# ----- Results -----

@dataclass(frozen=True)
class SimilarMovie:
    source_rank: int  # the source's place in the "best" ranking
    source: MovieDetails
    rank: int  # 1..SIMILAR_PER_MOVIE, within this source
    movie: MovieDetails
    similarity: float
    components: dict[str, float]  # feature name -> 0-1 score
    shared: dict[str, list[str]]  # feature name -> names both movies share


@dataclass(frozen=True)
class SimilarityRun:
    results: list[SimilarMovie]
    issues: list[Issue] = field(default_factory=list)
    parameters: dict = field(default_factory=dict)  # saved in the run report


def score_pair(source: MovieDetails, candidate: MovieDetails, ctx: ScoringContext,
               weights: Mapping[str, float]) -> tuple[float, dict[str, float], dict[str, list[str]]]:
    components = {name: FEATURES[name].score(source, candidate, ctx) for name in weights}
    total = sum(weights[name] * components[name] for name in weights)
    shared = {name: f.shared(source, candidate, ctx) for name, f in FEATURES.items()
              if f.shared and name in weights}
    return total, components, shared


# ----- Candidates and pre-score -----

@dataclass(frozen=True)
class Candidate:
    movie: Movie  # list data only: no keywords or cast yet
    keyword_hit: bool  # came from the rare-keyword search, so shares at least one
    pre_score: float


def pre_score(source_genres: set[int], movie: Movie, keyword_hit: bool,
              bonus: float = config.KEYWORD_HIT_BONUS) -> float:
    """Cheap ranking using only list data, to decide who gets a details call."""
    return (bonus if keyword_hit else 0.0) + jaccard(source_genres, set(movie.genre_ids))


def shortlist(source: MovieDetails, keyword_results: list[dict], genre_results: list[dict],
              exclude_ids: set[int], size: int) -> list[Candidate]:
    """Merge both searches, drop excluded movies, keep the best `size` by pre-score.

    Order: keyword matches first (bonus), then genre overlap, then more votes
    (fuller data), then id, so results are the same every run.
    """
    keyword_ids_found = {m["id"] for m in keyword_results}
    movies: dict[int, Movie] = {}
    for item in keyword_results + genre_results:
        if item["id"] not in exclude_ids:
            movies.setdefault(item["id"], Movie.from_tmdb(item))
    genres = _ids(source.genres)
    candidates = [Candidate(m, m.id in keyword_ids_found,
                            pre_score(genres, m, m.id in keyword_ids_found))
                  for m in movies.values()]
    candidates.sort(key=lambda c: (-c.pre_score, not c.keyword_hit, -c.movie.vote_count, c.movie.id))
    return candidates[:size]


# ----- The pipeline -----

def find_similar_movies(
    top: Sequence[RankedMovie],
    client: SimilarityClient,
    *,
    weights: Mapping[str, float] = config.SIMILARITY_WEIGHTS,
    per_movie: int = config.SIMILAR_PER_MOVIE,
    shortlist_size: int = config.SHORTLIST_SIZE,
    search_keywords: int = config.SEARCH_KEYWORDS,
    min_keyword_movies: int = config.MIN_KEYWORD_MOVIES,
    min_votes: int = config.CANDIDATE_MIN_VOTES,
    ignored_keywords: Sequence[str] = config.IGNORED_KEYWORDS,
    year_window: int = config.YEAR_WINDOW,
    max_workers: int = config.MAX_WORKERS,
) -> SimilarityRun:
    weights = validate_weights(weights)
    ignored = frozenset(k.casefold() for k in ignored_keywords)
    parameters = {
        "weights": {k: round(v, 4) for k, v in weights.items()},
        "per_movie": per_movie, "shortlist_size": shortlist_size,
        "search_keywords": search_keywords, "min_keyword_movies": min_keyword_movies,
        "candidate_min_votes": min_votes,
        "ignored_keywords": sorted(ignored), "year_window": year_window,
    }
    if not top:
        return SimilarityRun([], [], parameters)
    issues: list[Issue] = []
    pmap = lambda fn, items: parallel_map(fn, items, max_workers)

    # 1. Source details
    sources = pmap(client.get_movie_details, [r.movie.id for r in top])

    # 2. Keyword rarity across TMDB (among movies with min_votes+), for IDF
    total_movies = client.count_movies(min_votes=min_votes)
    source_keywords = sorted({k for s in sources for k in keyword_ids(s, ignored)})
    counts = pmap(lambda k: client.count_movies(min_votes=min_votes, with_keywords=str(k)),
                  source_keywords)
    doc_counts = dict(zip(source_keywords, counts))
    idf = build_idf(doc_counts, total_movies)
    unshareable = frozenset(k for k, df in doc_counts.items() if df < min_keyword_movies)
    parameters["idf_universe"] = total_movies

    # 3. Searches: rarest shareable keywords (any of them) and all genres
    def search(source: MovieDetails):
        shareable = keyword_ids(source, ignored) - unshareable
        rare = sorted(shareable, key=lambda k: (-idf[k], k))[:search_keywords]
        by_keyword = client.discover_by_features(
            with_keywords="|".join(map(str, rare)), min_votes=min_votes)["results"] if rare else []
        genre_ids = [g for g, _ in source.genres]
        by_genre = client.discover_by_features(
            with_genres=",".join(map(str, genre_ids)), min_votes=min_votes)["results"] if genre_ids else []
        return rare, by_keyword, by_genre

    searches = pmap(search, sources)

    # 4. Shortlists (never the source itself or another top movie: results must be new)
    exclude = {r.movie.id for r in top}
    shortlists = []
    for source, (rare, by_keyword, by_genre) in zip(sources, searches):
        if not rare:
            issues.append(_warn(IssueCode.NO_KEYWORDS,
                                f"'{source.title}' has no keywords shared with other movies; "
                                f"similar movies are found by genre and scored on genres, cast, "
                                f"director and year."))
        shortlists.append(shortlist(source, by_keyword, by_genre, exclude, shortlist_size))

    # 5. Details for every shortlisted candidate (deduplicated; cached in the client)
    candidate_ids = sorted({c.movie.id for sl in shortlists for c in sl})
    details = dict(zip(candidate_ids, pmap(client.get_movie_details, candidate_ids)))
    parameters["candidates_compared"] = len(candidate_ids)

    # 6-7. Score and keep the best per source
    ctx = ScoringContext(idf, ignored, year_window, unshareable)
    results: list[SimilarMovie] = []
    for ranked, source, sl in zip(top, sources, shortlists):
        scored = []
        for c in sl:
            movie = details[c.movie.id]
            total, components, shared = score_pair(source, movie, ctx, weights)
            scored.append((total, movie, components, shared))
        scored.sort(key=lambda s: (-s[0], -s[1].vote_count, s[1].id))
        picked = scored[:per_movie]
        if len(picked) < per_movie:
            issues.append(_warn(IssueCode.FEWER_SIMILAR_THAN_K,
                                f"Found only {len(picked)} similar movies for '{source.title}' "
                                f"(wanted {per_movie})."))
        results += [SimilarMovie(ranked.rank, source, i, movie, total, components, shared)
                    for i, (total, movie, components, shared) in enumerate(picked, 1)]

    return SimilarityRun(results, issues, parameters)


def _warn(code: IssueCode, message: str) -> Issue:
    logger.warning(message)
    return Issue(code=code, severity=Severity.WARNING, message=message)
