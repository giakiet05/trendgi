"""Store and query anonymized comment samples per content item (`item_comments`, plan v0.9.8 3.4)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from pymongo import UpdateOne
from pymongo.collection import Collection


def _parse_utc(value: str | datetime | None) -> datetime | None:
    """Parse an ISO UTC string or return an aware UTC datetime."""

    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def upsert_comments(collection: Collection, observations: Sequence[dict]) -> int:
    """Persist comment samples carried on accepted observations into `item_comments`.

    One document per `content_item_id` (`_id = content_item_id`) holds the freshest sample. A failed or skipped
    attempt never overwrites an existing `SUCCESS` sample, and an older observation never overwrites a newer one.

    Args:
        collection: `item_comments` collection.
        observations: Accepted observation documents parsed from Kafka.

    Returns:
        Number of comment documents written or updated.
    """

    candidates: dict[str, dict] = {}
    for obs in observations:
        content = obs.get("content") or {}
        sample = content.get("comments")
        if not isinstance(sample, dict):
            continue
        item_id = obs.get("content_item_id")
        if not isinstance(item_id, str) or not item_id:
            continue
        observed_at = _parse_utc(sample.get("observed_at")) or _parse_utc(obs.get("collected_at")) or datetime.now(timezone.utc)
        prev = candidates.get(item_id)
        if prev is not None:
            # Prefer SUCCESS over non-SUCCESS; otherwise prefer the newer observation.
            if prev["status"] == "SUCCESS" and sample.get("status") != "SUCCESS":
                continue
            if prev["status"] == sample.get("status") and prev["observed_at"] >= observed_at:
                continue
        candidates[item_id] = {
            "content_item_id": item_id,
            "source": obs.get("source"),
            "status": sample.get("status"),
            "observed_at": observed_at,
            "order": sample.get("order"),
            "items": list(sample.get("items") or []),
            "error_code": sample.get("error_code"),
            "updated_at": datetime.now(timezone.utc),
        }
    if not candidates:
        return 0
    existing = {
        row["_id"]: row
        for row in collection.find(
            {"_id": {"$in": list(candidates)}},
            projection={"status": 1, "observed_at": 1},
        )
    }
    ops: list[UpdateOne] = []
    for item_id, doc in candidates.items():
        current = existing.get(item_id)
        if current is not None:
            cur_status = current.get("status")
            cur_observed = _parse_utc(current.get("observed_at"))
            if cur_status == "SUCCESS" and doc["status"] != "SUCCESS":
                continue
            if cur_status == doc["status"] and cur_observed is not None and cur_observed >= doc["observed_at"]:
                continue
        ops.append(UpdateOne({"_id": item_id}, {"$set": doc}, upsert=True))
    if not ops:
        return 0
    collection.bulk_write(ops, ordered=False)
    return len(ops)


def comments_for_items(collection: Collection, item_ids: Sequence[str], *, limit_per_item: int = 20) -> dict[str, list[dict]]:
    """Load stored comments for the given content items, sorted by likes descending.

    Args:
        collection: `item_comments` collection.
        item_ids: Content item IDs to fetch comments for.
        limit_per_item: Maximum comments returned per item.

    Returns:
        Mapping from `content_item_id` to top comment dicts (`external_id`, `text`, `likes`, `published_at`,
        `author_hash`, `is_reply`, `source`).
    """

    if not item_ids:
        return {}
    result: dict[str, list[dict]] = {}
    cursor = collection.find(
        {"_id": {"$in": list(dict.fromkeys(item_ids))}, "status": "SUCCESS"},
        projection={"source": 1, "items": 1},
    )
    for row in cursor:
        source = row.get("source")
        items = [
            {**entry, "source": source}
            for entry in (row.get("items") or [])
            if isinstance(entry, dict) and isinstance(entry.get("text"), str) and entry["text"].strip()
        ]
        items.sort(key=lambda c: (-(c.get("likes") or 0), str(c.get("external_id") or "")))
        if items:
            result[row["_id"]] = items[:limit_per_item]
    return result
