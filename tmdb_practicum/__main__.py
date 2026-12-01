"""Command-line entry point: python -m tmdb_practicum 2023

Wiring only: parse arguments, call each step, report. No business logic here.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time

from . import config
from .pool import NoMoviesFoundError, fetch_candidate_pool, validate_year
from .tmdb_client import TMDBClient, TMDBError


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
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s: %(message)s")
    started = time.perf_counter()

    try:
        year = validate_year(args.year)
        client = TMDBClient.from_env()
        pool = fetch_candidate_pool(client, year, pool_size=args.pool_size, min_votes=args.min_votes)
    except (ValueError, TMDBError, NoMoviesFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    # Temporary output until ranking and CSV writing exist (steps 2+).
    flagged = sum(m.below_vote_floor for m in pool)
    note = f"; {flagged} below the floor, marked *" if flagged else ""
    print(f"Candidate pool for {year}: {len(pool)} movies "
          f"(most-voted first, floor {args.min_votes} votes{note})\n")
    def row(i, movie):
        flag = "  * below vote floor" if movie.below_vote_floor else ""
        return f"  {i:>3}  {movie.vote_count:>6}  {movie.vote_average:>4.1f}  {movie.title}{flag}"

    print(f"  {'#':>3}  {'votes':>6}  {'avg':>4}  title")
    for i, movie in enumerate(pool[:15], 1):
        print(row(i, movie))
    if len(pool) > 15:
        print("  ...\n" + row(len(pool), pool[-1]))

    elapsed = time.perf_counter() - started
    print(f"\nDone: {client.request_count} API calls in {elapsed:.2f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
