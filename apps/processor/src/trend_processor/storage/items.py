"""Write and query `content_items` documents."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from pymongo import UpdateOne
from pymongo.collection import Collection

from trend_processor.preprocessing.selection import ItemSummary


def write_summaries(collection: Collection, summaries: Sequence[ItemSummary]) -> int:
    """Upsert recomputed item fields; `topic_membership` is only initialized on insert.

    Args:
        collection: `content_items`.
        summaries: Recomputed summaries.

    Returns:
        Number of items inserted or modified.
    """

    if not summaries:
        return 0
    operations = []
    for summary in summaries:
        fields = {key: value for key, value in summary.fields.items() if key != "_id"}
        operations.append(UpdateOne(
            {"_id": summary.fields["_id"]},
            {"$set": fields, "$setOnInsert": {"topic_membership": None}},
            upsert=True,
        ))
    result = collection.bulk_write(operations, ordered=False)
    return result.upserted_count + result.modified_count


def item_ids_in_window(
    collection: Collection,
    *,
    last_seen_from: datetime,
    last_seen_until: datetime,
    sources: Sequence[str] | None,
) -> list[str]:
    """Return items last seen within `[last_seen_from, last_seen_until)`.

    Args:
        collection: `content_items`.
        last_seen_from: Inclusive lower bound (UTC).
        last_seen_until: Exclusive upper bound (UTC).
        sources: Optional source filter.

    Returns:
        Content item IDs.
    """

    query: dict = {"last_seen_at": {"$gte": last_seen_from, "$lt": last_seen_until}}
    if sources:
        query["source"] = {"$in": list(sources)}
    return [row["_id"] for row in collection.find(query, projection={"_id": 1})]
