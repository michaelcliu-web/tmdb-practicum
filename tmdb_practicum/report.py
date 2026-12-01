"""Run report: a small JSON file saved next to the CSVs.

Logs disappear when the terminal closes. This file keeps the run-level caveats
(fallback used, fewer than 10 movies, no results, errors) with the data, so anyone
opening the CSVs later can tell an incomplete result from a bug.
Row-level caveats stay in the CSV itself (the below_vote_floor column).
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path

from . import config
from .models import Issue, IssueCode, PoolResult, Severity
from .ranking import RankingResult
from .similarity import SimilarityRun


def run_status(issues: list[Issue]) -> str:
    """Summarise a run in one word that scripts can check."""
    if any(i.severity is Severity.ERROR for i in issues):
        return "error"  # no results could be produced
    if any(i.code is IssueCode.NO_RATED_MOVIES for i in issues):
        return "no_results"  # valid query, empty answer; no CSVs are written
    if issues:
        return "ok_with_warnings"
    return "ok"


def build_report(
    *,
    year: int,
    issues: list[Issue],
    pool: PoolResult | None = None,
    ranking: RankingResult | None = None,
    similarity: SimilarityRun | None = None,
    api_calls: int = 0,
    elapsed_seconds: float = 0.0,
    output_files: list[str] | None = None,
) -> dict:
    report = {
        "status": run_status(issues),
        "year": year,
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "settings": {
            "pool_size": config.POOL_SIZE,
            "min_votes": pool.min_votes if pool else config.MIN_VOTES,
            "fallback_min_votes": config.FALLBACK_MIN_VOTES,
            "top_n": config.TOP_N,
        },
        "issues": [
            {"code": i.code.value, "severity": i.severity.value, "message": i.message}
            for i in issues
        ],
        "api_calls": api_calls,
        "elapsed_seconds": round(elapsed_seconds, 2),
        "output_files": output_files or [],
    }
    if pool is not None:
        report["pool"] = {
            "movies": len(pool.movies),
            "met_min_votes": pool.qualified_count,
            "below_vote_floor": pool.fallback_count,
        }
    if ranking is not None and ranking.ranked:
        # C and m make every score reproducible by hand, even after TMDB data drifts
        report["ranking"] = {"method": ranking.method, **ranking.parameters}
    if similarity is not None and similarity.results:
        report["similarity"] = {"similar_movies": len(similarity.results), **similarity.parameters}
    return report


def write_report(report: dict, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / f"run_report_{report['year']}.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    return path
