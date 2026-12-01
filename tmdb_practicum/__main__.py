"""Command-line entry point: python -m tmdb_practicum 2023

Wiring only: parse arguments, call each step, turn failures into Issues, write the
run report. No business logic here.

Exit codes: 0 = status ok / ok_with_warnings / no_results,
            1 = status error (some or all output missing; the report says which).
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from . import config
from .models import Issue, IssueCode, PoolResult, Severity
from .pool import fetch_candidate_pool, validate_year
from .ranking import BayesianRanker, RankingResult
from .csv_writer import write_similar_movies, write_top_movies
from .report import build_report, write_report
from .similarity import SimilarityRun, find_similar_movies, validate_weights
from .sorting import apply_sort_orders
from .tmdb_client import TMDBAuthError, TMDBClient, TMDBError


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m tmdb_practicum",
        description="Find a year's best movies on TMDB, plus similar films.",
    )
    parser.add_argument("year", type=int, help="release year, e.g. 2023")
    parser.add_argument("--pool-size", type=int, default=config.POOL_SIZE,
                        help=f"how many of the year's most-voted movies to rank (default {config.POOL_SIZE})")
    parser.add_argument("--min-votes", type=int, default=config.MIN_VOTES,
                        help=f"ignore movies with fewer votes (default {config.MIN_VOTES})")
    parser.add_argument("--output-dir", type=Path, default=Path("output"),
                        help="where CSVs and the run report are written (default ./output)")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s: %(message)s")
    started = time.perf_counter()
    # Checked before any API call, outside the try: a bad config value is a bug, not an Issue
    ranker = BayesianRanker()
    validate_weights(config.SIMILARITY_WEIGHTS)

    client: TMDBClient | None = None
    pool: PoolResult | None = None
    ranking: RankingResult | None = None
    similarity: SimilarityRun | None = None
    issues: list[Issue] = []

    try:
        year = validate_year(args.year)
        client = TMDBClient.from_env()
        pool = fetch_candidate_pool(client, year, pool_size=args.pool_size,
                                    min_votes=args.min_votes)
        issues += pool.issues
        ranking = ranker.rank(pool.movies)
    except ValueError as exc:
        issues.append(_error(IssueCode.INVALID_YEAR, exc))
    except TMDBAuthError as exc:  # before TMDBError, since it is a subclass
        issues.append(_error(IssueCode.AUTH_FAILED, exc))
    except TMDBError as exc:
        issues.append(_error(IssueCode.API_ERROR, exc))

    output_files: list[str] = []
    top = ranking.top(config.TOP_N) if ranking is not None else []
    if pool is not None and ranking is not None:
        _print_top(pool, ranking)

    if top:  # rule 4 (no rated movies): no CSVs, the report explains why
        _write(lambda: write_top_movies(apply_sort_orders(top), pool.year, args.output_dir),
               output_files, issues)
        try:
            similarity = find_similar_movies(top, client)
            issues += similarity.issues
        except TMDBError as exc:  # CSV 1 is already saved; the report records what's missing
            issues.append(_error(IssueCode.API_ERROR, exc))
        if similarity is not None and similarity.results:
            _print_similar(similarity)
            _write(lambda: write_similar_movies(similarity.results, pool.year, args.output_dir),
                   output_files, issues)

    report = build_report(
        year=args.year,
        issues=issues,
        pool=pool,
        ranking=ranking,
        similarity=similarity,
        api_calls=client.request_count if client else 0,
        elapsed_seconds=time.perf_counter() - started,
        output_files=output_files,
    )
    report_path = write_report(report, args.output_dir)

    print()
    for path in output_files:
        print(f"Wrote {path}")
    print(f"Status: {report['status']} | {report['api_calls']} API calls in "
          f"{report['elapsed_seconds']:.2f}s | report: {report_path}")
    return 1 if report["status"] == "error" else 0


def _error(code: IssueCode, exc: Exception) -> Issue:
    print(f"Error: {exc}", file=sys.stderr)
    return Issue(code=code, severity=Severity.ERROR, message=str(exc))


def _write(write, output_files: list[str], issues: list[Issue]) -> None:
    """Run one file writer, recording the path or an OUTPUT_ERROR."""
    try:
        output_files.append(str(write()))
    except OSError as exc:
        issues.append(_error(IssueCode.OUTPUT_ERROR, exc))


def _print_similar(similarity: SimilarityRun) -> None:
    print("\nSimilar movies:")
    current = None
    for r in similarity.results:
        if r.source.id != current:
            current = r.source.id
            print(f"  {r.source.title}")
        print(f"      {r.rank}. {r.movie.title} ({r.movie.year or '?'})  {r.similarity:.2f}")


def _print_top(pool: PoolResult, ranking: RankingResult) -> None:
    """Short terminal summary; the CSV holds the three sort orders."""
    note = f"; {pool.fallback_count} below the floor, marked *" if pool.fallback_count else ""
    print(f"Candidate pool for {pool.year}: {len(pool.movies)} movies "
          f"(floor {pool.min_votes} votes{note})")
    if not ranking.ranked:
        return
    p = ranking.parameters
    print(f"Ranking: {ranking.method}, C={p['C']:.2f} (mean rating), "
          f"m={p['m']:.0f} (p{p['prior_percentile']:g} of vote counts)\n")
    print(f"  {'#':>3}  {'score':>5}  {'avg':>4}  {'votes':>6}  title")
    for r in ranking.top(config.TOP_N):
        flag = "  * below vote floor" if r.movie.below_vote_floor else ""
        print(f"  {r.rank:>3}  {r.score:>5.2f}  {r.movie.vote_average:>4.1f}  "
              f"{r.movie.vote_count:>6}  {r.movie.title}{flag}")


if __name__ == "__main__":
    sys.exit(main())
