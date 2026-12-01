"""Run a function over many items in parallel threads, keeping input order."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, TypeVar

from . import config

T = TypeVar("T")
R = TypeVar("R")


def parallel_map(fn: Callable[[T], R], items: Iterable[T],
                 max_workers: int = config.MAX_WORKERS) -> list[R]:
    """Like list(map(fn, items)) but concurrent; results come back in input order.

    Suited to network calls, where threads spend most of their time waiting.
    """
    items = list(items)
    if len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(max_workers, len(items))) as pool:
        return list(pool.map(fn, items))
