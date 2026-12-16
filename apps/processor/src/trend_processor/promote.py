"""Promote a validated backtest namespace to live (`namespace: None`) and roll back safely (plan v0.9.18).

Only derived analytics collections (`topics`, `topic_analyses`, `trends`, `trend_analyses`, and
`pipeline_runs.parameters.topic_namespace`) participate in the swap. Immutable source collections
(`content_items`, `item_documents`, `document_embeddings`, `item_observations`, `scraper_*`,
`keyword_proposals`, `public_traffic`, `public_feedback`, `llm_analysis_cache`) are never modified.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pymongo.database import Database

from trend_processor.storage.processing import (
    TOPIC_ANALYSES,
    TOPICS,
    TREND_ANALYSES,
    TRENDS,
)

RUNS = "pipeline_runs"

# Collections carrying a top-level `namespace` field that belong to a live/backtest series.
# `keyword_proposals` is intentionally excluded so historical backtest proposals are never pushed to live scrapers.
SWAPPED_COLLECTIONS = (TOPICS, TOPIC_ANALYSES, TRENDS, TREND_ANALYSES)
PROMOTIONS_COLLECTION = "namespace_promotions"
ACTIVE_RUN_STATUSES = ("QUEUED", "RUNNING")


def _default_archive_name(now: datetime) -> str:
    """Generate a unique archive namespace label from a UTC timestamp."""

    return f"archive-{now.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def _live_namespace_filter(field: str = "namespace") -> dict:
    """Match documents belonging to the live production namespace (`None` or absent)."""

    return {"$or": [{field: None}, {field: {"$exists": False}}]}


def _has_active_live_runs(db: Database) -> bool:
    """Return whether any live pipeline run is currently QUEUED or RUNNING."""

    query = {
        "status": {"$in": list(ACTIVE_RUN_STATUSES)},
        **_live_namespace_filter("parameters.topic_namespace"),
    }
    return db[RUNS].count_documents(query) > 0


def _counts_for_namespace(db: Database, namespace: str | None) -> dict[str, int]:
    """Count documents in every swapped collection plus `pipeline_runs` for one namespace."""

    ns_filter = _live_namespace_filter("namespace") if namespace is None else {"namespace": namespace}
    run_filter = _live_namespace_filter("parameters.topic_namespace") if namespace is None else {"parameters.topic_namespace": namespace}
    counts = {name: int(db[name].count_documents(ns_filter)) for name in SWAPPED_COLLECTIONS}
    counts[RUNS] = int(db[RUNS].count_documents(run_filter))
    return counts


def _swap_namespace(
    db: Database,
    *,
    incoming: str,
    outgoing: str,
    action: str,
    dry_run: bool,
    allow_active_runs: bool,
    now: datetime,
) -> dict[str, object]:
    """Move live (`None`) to `outgoing` and `incoming` to live (`None`), recording an audit entry."""

    if not incoming or not incoming.strip():
        raise ValueError("source namespace must be a non-empty string")
    if not outgoing or not outgoing.strip():
        raise ValueError("archive namespace must be a non-empty string")
    if incoming == outgoing:
        raise ValueError(f"source and archive namespaces must differ: {incoming!r}")
    if not allow_active_runs and _has_active_live_runs(db):
        raise RuntimeError("cannot swap live namespace while a live pipeline run is QUEUED or RUNNING; pause schedule first")

    incoming_counts = _counts_for_namespace(db, incoming)
    if sum(incoming_counts.values()) == 0:
        raise ValueError(f"namespace {incoming!r} has no topics, trends, or pipeline runs to promote")

    outgoing_existing = _counts_for_namespace(db, outgoing)
    if sum(outgoing_existing.values()) > 0:
        raise ValueError(f"target archive namespace {outgoing!r} already contains documents; pick an unused name")

    live_counts = _counts_for_namespace(db, None)
    summary: dict[str, object] = {
        "action": action,
        "dry_run": dry_run,
        "incoming_namespace": incoming,
        "archive_namespace": outgoing,
        "executed_at": now.isoformat(),
        "live_archived_counts": live_counts,
        "incoming_promoted_counts": incoming_counts,
    }
    if dry_run:
        return summary

    # Step 1: Move current live documents (`None` or missing field) into the archive namespace.
    for col in SWAPPED_COLLECTIONS:
        db[col].update_many(_live_namespace_filter("namespace"), {"$set": {"namespace": outgoing}})
    db[RUNS].update_many(_live_namespace_filter("parameters.topic_namespace"),
                         {"$set": {"parameters.topic_namespace": outgoing}})

    # Step 2: Promote the validated namespace into live (`None`).
    for col in SWAPPED_COLLECTIONS:
        db[col].update_many({"namespace": incoming}, {"$set": {"namespace": None}})
    db[RUNS].update_many({"parameters.topic_namespace": incoming},
                         {"$set": {"parameters.topic_namespace": None}})

    db[PROMOTIONS_COLLECTION].insert_one({
        "action": action,
        "incoming_namespace": incoming,
        "archive_namespace": outgoing,
        "executed_at": now,
        "live_archived_counts": live_counts,
        "incoming_promoted_counts": incoming_counts,
    })
    return summary


def promote_namespace(
    db: Database,
    source_namespace: str,
    *,
    archive_namespace: str | None = None,
    dry_run: bool = False,
    allow_active_runs: bool = False,
    now: datetime | None = None,
) -> dict[str, object]:
    """Promote a backtest namespace into live (`namespace: None`), archiving previous live data.

    Args:
        db: Processor MongoDB database.
        source_namespace: Validated backtest namespace (e.g. `bt-v0918`).
        archive_namespace: Destination namespace for previous live data; auto-generated UTC name when omitted.
        dry_run: When True, validate preconditions and report counts without modifying MongoDB.
        allow_active_runs: Bypass the active live-run safety check (testing/emergency only).
        now: Optional UTC timestamp for deterministic testing.

    Returns:
        Summary dictionary with pre/post counts and the archive namespace needed for rollback.

    Raises:
        ValueError: Invalid, empty, missing, or colliding namespace names.
        RuntimeError: A live pipeline run is currently QUEUED or RUNNING.
    """

    timestamp = now or datetime.now(timezone.utc)
    archive = archive_namespace or _default_archive_name(timestamp)
    return _swap_namespace(
        db,
        incoming=source_namespace.strip(),
        outgoing=archive.strip(),
        action="promote",
        dry_run=dry_run,
        allow_active_runs=allow_active_runs,
        now=timestamp,
    )


def rollback_namespace(
    db: Database,
    archive_namespace: str,
    *,
    displaced_namespace: str | None = None,
    dry_run: bool = False,
    allow_active_runs: bool = False,
    now: datetime | None = None,
) -> dict[str, object]:
    """Restore a previously archived live namespace back to `namespace: None`.

    Args:
        db: Processor MongoDB database.
        archive_namespace: Archive namespace created by `promote_namespace` (e.g. `archive-20261215T040000Z`).
        displaced_namespace: Namespace to hold the currently live documents being rolled back; auto-generated when omitted.
        dry_run: When True, validate preconditions and report counts without modifying MongoDB.
        allow_active_runs: Bypass the active live-run safety check.
        now: Optional UTC timestamp for deterministic testing.

    Returns:
        Summary dictionary with restored and displaced counts.
    """

    timestamp = now or datetime.now(timezone.utc)
    displaced = displaced_namespace or f"rollback-{timestamp.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    return _swap_namespace(
        db,
        incoming=archive_namespace.strip(),
        outgoing=displaced.strip(),
        action="rollback",
        dry_run=dry_run,
        allow_active_runs=allow_active_runs,
        now=timestamp,
    )


def latest_promotion(db: Database) -> Mapping[str, object] | None:
    """Return the most recent promotion audit record, or None when none exists."""

    return db[PROMOTIONS_COLLECTION].find_one(sort=[("executed_at", -1)])
