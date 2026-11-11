"""Write and read immutable `item_observations` documents."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from pymongo.collection import Collection
from pymongo.errors import BulkWriteError

from trend_processor.execution.models import OffsetRange

_DUPLICATE_KEY = 11000


def insert_observations(collection: Collection, documents: Sequence[dict]) -> tuple[int, int]:
    """Insert observations, treating duplicate keys as already-stored replays.

    Args:
        collection: `item_observations`.
        documents: Observation documents keyed by `event_id`.

    Returns:
        `(inserted, replayed)` counts.

    Raises:
        BulkWriteError: Any write error other than a duplicate key.
    """

    if not documents:
        return 0, 0
    try:
        result = collection.insert_many(documents, ordered=False)
        return len(result.inserted_ids), 0
    except BulkWriteError as error:
        errors = error.details.get("writeErrors", [])
        if any(item.get("code") != _DUPLICATE_KEY for item in errors):
            raise
        return error.details.get("nInserted", 0), len(errors)


def item_ids_in_ranges(collection: Collection, ranges: Iterable[OffsetRange]) -> list[str]:
    """Return item IDs whose observations were stored from the given Kafka ranges.

    Derived from stored Kafka coordinates, so it survives process restarts.

    Args:
        collection: `item_observations`.
        ranges: Sealed offset ranges.

    Returns:
        Distinct content item IDs.
    """

    clauses = [
        {"kafka.topic": r.topic, "kafka.partition": r.partition, "kafka.offset": {"$gte": r.start_offset, "$lt": r.end_offset}}
        for r in ranges if not r.is_empty
    ]
    if not clauses:
        return []
    pipeline = [{"$match": {"$or": clauses}}, {"$group": {"_id": "$content_item_id"}}]
    return [row["_id"] for row in collection.aggregate(pipeline)]


def observations_by_item(collection: Collection, item_ids: Sequence[str]) -> dict[str, list[dict]]:
    """Load every observation of the given items.

    Args:
        collection: `item_observations`.
        item_ids: Items to load (bounded by the caller's batch size).

    Returns:
        Observations grouped by content item ID.
    """

    grouped: dict[str, list[dict]] = defaultdict(list)
    for observation in collection.find({"content_item_id": {"$in": list(item_ids)}}):
        grouped[observation["content_item_id"]].append(observation)
    return dict(grouped)
