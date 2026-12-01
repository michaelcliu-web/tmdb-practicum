"""Command-line entry point: python -m tmdb_practicum 2023

Wiring only: parse arguments, call each step, turn failures into Issues, write the
run report. No business logic here.

Exit codes: 0 = results produced (status ok / ok_with_warnings / no_results),
            1 = error, nothing produced (status error).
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
from .report import build_report, write_report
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

    client: TMDBClient | None = None
    pool: PoolResult | None = None
    issues: list[Issue] = []

    try:
        year = validate_year(args.year)
        client = TMDBClient.from_env()
        pool = fetch_candidate_pool(client, year, pool_size=args.pool_size,
                                    min_votes=args.min_votes)
        issues += pool.issues
    except ValueError as exc:
        issues.append(_error(IssueCode.INVALID_YEAR, exc))
    except TMDBAuthError as exc:  # before TMDBError, since it is a subclass
        issues.append(_error(IssueCode.AUTH_FAILED, exc))
    except TMDBError as exc:
        issues.append(_error(IssueCode.API_ERROR, exc))

    if pool is not None:
        _print_pool(pool)

    report = build_report(
        year=args.year,
        issues=issues,
        pool=pool,
        api_calls=client.request_count if client else 0,
        elapsed_seconds=time.perf_counter() - started,
    )
    report_path = write_report(report, args.output_dir)

    print(f"\nStatus: {report['status']} | {report['api_calls']} API calls in "
          f"{report['elapsed_seconds']:.2f}s | report: {report_path}")
    return 1 if report["status"] == "error" else 0


def _error(code: IssueCode, exc: Exception) -> Issue:
    print(f"Error: {exc}", file=sys.stderr)
    return Issue(code=code, severity=Severity.ERROR, message=str(exc))


def _print_pool(pool: PoolResult) -> None:
    """Temporary output until ranking and CSV writing exist (steps 2+)."""
    note = f"; {pool.fallback_count} below the floor, marked *" if pool.fallback_count else ""
    print(f"Candidate pool for {pool.year}: {len(pool.movies)} movies "
          f"(most-voted first, floor {pool.min_votes} votes{note})\n")
    if not pool.movies:
        return

    def row(i, movie):
        flag = "  * below vote floor" if movie.below_vote_floor else ""
        return f"  {i:>3}  {movie.vote_count:>6}  {movie.vote_average:>4.1f}  {movie.title}{flag}"

    print(f"  {'#':>3}  {'votes':>6}  {'avg':>4}  title")
    for i, movie in enumerate(pool.movies[:15], 1):
        print(row(i, movie))
    if len(pool.movies) > 15:
        print("  ...\n" + row(len(pool.movies), pool.movies[-1]))


if __name__ == "__main__":
    sys.exit(main())
