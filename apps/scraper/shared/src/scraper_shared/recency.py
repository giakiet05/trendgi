"""Skip posts published before a crawl cutoff and decide when a result list stops being relevant."""

from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta, timezone

# Query words shorter than this (after removing accents) are too common in Vietnamese to identify
# a subject on their own ("hà", "nội", "đêm", "diễn"); longer ones ("bigbang", "olympia") are kept.
MIN_TERM_CHARS = 5


def published_cutoff(max_age_hours: int, now: datetime | None = None) -> datetime | None:
    """Return the earliest publication time still worth collecting.

    Args:
        max_age_hours: Maximum post age in hours; 0 disables the cutoff.
        now: Current time (UTC); defaults to the real clock.

    Returns:
        Aware UTC cutoff, or None when disabled.

    Raises:
        ValueError: The age is negative.
    """

    if max_age_hours < 0:
        raise ValueError("max_age_hours must not be negative")
    if max_age_hours == 0:
        return None
    return (now or datetime.now(timezone.utc)) - timedelta(hours=max_age_hours)


def is_older(published_at: str | None, cutoff: datetime | None) -> bool:
    """Tell whether a post was published before the cutoff.

    Args:
        published_at: ISO 8601 publication time from a raw event (`Z` or offset), or None.
        cutoff: Output of `published_cutoff`.

    Returns:
        True only when both values are known and the post is older; unknown dates are kept.
    """

    if cutoff is None or not published_at:
        return False
    try:
        published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    return published < cutoff


def fold(text: str) -> str:
    """Return case- and accent-insensitive text ("Đêm Diễn" -> "dem dien")."""

    decomposed = unicodedata.normalize("NFD", text.casefold().replace("đ", "d"))
    return " ".join("".join(char for char in decomposed if not unicodedata.combining(char)).split())


def query_terms(query: str) -> tuple[str, ...]:
    """Return the words that identify the subject of a search query.

    Args:
        query: Keyword query, e.g. "đêm diễn bigbang".

    Returns:
        Folded words of at least `MIN_TERM_CHARS` characters, or the whole folded query when it has none.
    """

    words = fold(query).split()
    terms = tuple(dict.fromkeys(word for word in words if len(word) >= MIN_TERM_CHARS))
    return terms or ((" ".join(words),) if words else ())


def mentions_query(text: str, terms: tuple[str, ...]) -> bool:
    """Tell whether a post mentions at least one subject word of its query.

    Args:
        text: Title and text of the post.
        terms: Output of `query_terms`.

    Returns:
        True when any term occurs in the folded text (or when there are no terms).
    """

    if not terms:
        return True
    folded = fold(text)
    return any(term in folded for term in terms)
