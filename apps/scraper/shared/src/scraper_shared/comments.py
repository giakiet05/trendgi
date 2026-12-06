"""Shared privacy hashing and top-post selection helpers for comment enrichment (plan v0.9.8 3.4)."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from trend_contracts import RawPostEvent

_INTERACTION_FIELDS = ("likes", "comments", "shares", "reposts", "quotes", "saves")


def hash_author(source: str, raw_author_id: str | None, *, salt: str) -> str | None:
    """Return a salted SHA-256 hex digest of a comment author identifier, never storing raw names.

    Args:
        source: Platform name (e.g. "youtube").
        raw_author_id: Platform-specific author ID or handle; None/blank returns None.
        salt: Deployment salt mixed into the hash.

    Returns:
        32-character lowercase hex digest, or None when `raw_author_id` is absent.
    """

    if not isinstance(raw_author_id, str) or not raw_author_id.strip():
        return None
    digest = hashlib.sha256(f"{salt}:{source}:{raw_author_id.strip()}".encode("utf-8")).hexdigest()
    return digest[:32]


def _interaction_total(event: RawPostEvent) -> float:
    """Sum observed interaction counts (excluding views) on one raw post event."""

    metrics = event.get("metrics")
    if not isinstance(metrics, dict):
        return 0.0
    total = 0.0
    for name in _INTERACTION_FIELDS:
        value = metrics.get(name)
        if isinstance(value, int | float) and not isinstance(value, bool):
            total += float(value)
    return total


def select_top_for_comments(events: Sequence[RawPostEvent], *, limit: int) -> list[RawPostEvent]:
    """Pick up to `limit` posts with the highest interactions for comment collection (plan v0.9.8 3.4).

    Posts whose observed `metrics.comments` is explicitly 0 are skipped to avoid wasting API quota or browser
    requests on posts that have no comments.

    Args:
        events: Candidate raw post events from one target or batch.
        limit: Maximum number of posts to select (`K`).

    Returns:
        Selected events ordered by interactions descending, tie-broken by views then `external_id`.
    """

    if limit <= 0 or not events:
        return []
    eligible: list[RawPostEvent] = []
    for event in events:
        metrics = event.get("metrics")
        if isinstance(metrics, dict) and metrics.get("comments") == 0:
            continue
        eligible.append(event)
    eligible.sort(
        key=lambda e: (
            -_interaction_total(e),
            -(int((e.get("metrics") or {}).get("views") or 0)),
            str(e.get("external_id") or ""),
        )
    )
    return eligible[:limit]
