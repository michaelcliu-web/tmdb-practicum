"""Step 2b: show the top movies in three orders.

  by_votes                    vote_count, highest first
  by_title                    title, case-insensitive (articles kept)
  by_title_ignoring_articles  the same, after removing one leading article

Title comparison rules (both title orders):
  - case-insensitive
  - digits are ignored when the title also has letters ("10 Cloverfield Lane"
    sorts under C); ties fall back to the full title, so sequels stay in order
  - titles made only of numbers ("1917", "300") go last, by numeric value

Orders live in the SORT_ORDERS registry: add an entry and the CSV picks it up.
Articles come from config.ARTICLES: add a word or a language without code changes.
Pure logic, no network.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Sequence

from . import config
from .ranking import RankedMovie

_DIGITS = re.compile(r"\d+")
_SPACES = re.compile(r"\s+")


# ----- Articles -----

def active_articles() -> list[str]:
    """Articles for every active language in config, without duplicates."""
    words: list[str] = []
    for language in config.ACTIVE_ARTICLE_LANGUAGES:
        words += [w for w in config.ARTICLES.get(language, []) if w not in words]
    return words


def build_article_pattern(articles: Sequence[str]) -> re.Pattern:
    """One case-insensitive regex such as ^(the|an|a)\\s+

    ^      only at the start of the title
    \\s+   the article must be followed by whitespace, so "Theory" and "A.I." are safe
    Longest words first so "an" is tried before "a"; re.escape keeps characters
    like "." or "'" literal if such articles are added later.
    """
    words = sorted(articles, key=len, reverse=True)
    alternatives = "|".join(re.escape(w) for w in words)
    return re.compile(rf"^({alternatives})\s+", re.IGNORECASE)


@lru_cache(maxsize=1)
def default_article_pattern() -> re.Pattern:
    """Built once from config, then reused for every title."""
    return build_article_pattern(active_articles())


def strip_leading_article(text: str, pattern: re.Pattern) -> str:
    """Remove one leading article ("The A-Team" -> "A-Team"), never the whole title."""
    stripped = pattern.sub("", text, count=1)
    return stripped if stripped.strip() else text


# ----- Title sort keys -----

@dataclass(frozen=True, order=True)
class TitleKey:
    """Compared field by field: titles with letters first, number-only titles last."""

    numeric_only: bool  # False sorts before True
    number: int  # only used to order number-only titles: 300 < 1917 < 2012
    text: str  # what is compared, and shown in the CSV's title_sort_key column


def title_sort_key(title: str, *, ignore_articles: bool, pattern: re.Pattern) -> TitleKey:
    text = title.casefold().strip()

    if not any(ch.isalpha() for ch in text):
        digits = _DIGITS.search(text)
        return TitleKey(numeric_only=True, number=int(digits.group()) if digits else 0, text=text)

    without_digits = _DIGITS.sub(" ", text)
    if without_digits != text:
        # Tidy what removing digits leaves behind: "2001: a space odyssey" -> "a space odyssey"
        without_digits = _SPACES.sub(" ", without_digits).strip().lstrip(string.punctuation + " ")
    text = without_digits

    if ignore_articles:
        text = strip_leading_article(text, pattern)
    return TitleKey(numeric_only=False, number=0, text=text)


# ----- The three orders -----

def sort_by_votes(movies: Sequence[RankedMovie]) -> list[RankedMovie]:
    return sorted(movies, key=lambda r: (-r.movie.vote_count, r.movie.title.casefold(), r.movie.id))


def sort_by_title(movies: Sequence[RankedMovie], pattern: re.Pattern | None = None) -> list[RankedMovie]:
    return _sort_by_title_key(movies, ignore_articles=False, pattern=pattern)


def sort_by_title_ignoring_articles(
    movies: Sequence[RankedMovie], pattern: re.Pattern | None = None
) -> list[RankedMovie]:
    return _sort_by_title_key(movies, ignore_articles=True, pattern=pattern)


def _sort_by_title_key(movies, *, ignore_articles: bool, pattern: re.Pattern | None):
    pattern = pattern or default_article_pattern()
    return sorted(
        movies,
        key=lambda r: (
            title_sort_key(r.movie.title, ignore_articles=ignore_articles, pattern=pattern),
            r.movie.title.casefold(),  # tie-break: full title, so "Vol. 2" before "Vol. 3"
            r.movie.id,
        ),
    )


# ----- Registry -----

@dataclass(frozen=True)
class SortOrder:
    name: str
    sort: Callable[[Sequence[RankedMovie]], list[RankedMovie]]
    # What the order compared, for the CSV's title_sort_key column ("" if not a title order)
    key_text: Callable[[RankedMovie], str]


def _title_key_text(ignore_articles: bool) -> Callable[[RankedMovie], str]:
    return lambda r: title_sort_key(
        r.movie.title, ignore_articles=ignore_articles, pattern=default_article_pattern()
    ).text


SORT_ORDERS: dict[str, SortOrder] = {
    order.name: order
    for order in (
        SortOrder("by_votes", sort_by_votes, lambda r: ""),
        SortOrder("by_title", sort_by_title, _title_key_text(ignore_articles=False)),
        SortOrder("by_title_ignoring_articles", sort_by_title_ignoring_articles,
                  _title_key_text(ignore_articles=True)),
    )
}


@dataclass(frozen=True)
class SortedRow:
    """One CSV row: a movie's position within one sort order."""

    sort_order: str
    position: int  # 1-based, within this sort order
    ranked_movie: RankedMovie  # includes best rank, score and the below_vote_floor flag
    title_sort_key: str


def apply_sort_orders(
    top_movies: Sequence[RankedMovie], orders: dict[str, SortOrder] = SORT_ORDERS
) -> list[SortedRow]:
    """Every registered order applied to the same movies, grouped by order (long format)."""
    rows: list[SortedRow] = []
    for order in orders.values():
        for position, ranked in enumerate(order.sort(top_movies), 1):
            rows.append(SortedRow(order.name, position, ranked, order.key_text(ranked)))
    return rows
