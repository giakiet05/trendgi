"""Write and read immutable `item_observations` documents."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence

from pymongo.collection import Collection
from pymongo.errors import BulkWriteError

from trend_processor.offsets import OffsetRange
from trend_processor.preprocessing.cleaning import (
    channel_key,
    signatures_from_observations,
)
from trend_processor.steps.batching import chunked

_LOOKUP_BATCH = 1000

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


def channel_signatures(collection: Collection, item_ids: Sequence[str]) -> dict[str, frozenset[str]]:
    """Compute signature hashtags of every channel that published one of the given items.

    A channel's signature is derived from all of its stored items, not only the selected ones,
    so a small ingest batch still recognises the channel's habitual hashtags.

    Args:
        collection: `item_observations`.
        item_ids: Items about to be built.

    Returns:
        Signature hashtags per channel key; channels without a signature are omitted.
    """

    channels: set[tuple[str, str, str]] = set()
    for chunk in chunked(item_ids, _LOOKUP_BATCH):
        for row in collection.find({"content_item_id": {"$in": chunk}}, projection={"source": 1, "author": 1}):
            if channel_key(row["source"], row.get("author")) is None:
                continue
            author = row.get("author") or {}
            # Query by the same identifier channel_key uses, so signatures cover exactly that channel.
            field, value = ("author.external_id", author["external_id"]) if author.get("external_id") else ("author.username", author["username"])
            channels.add((row["source"], field, value))
    grouped: dict[str, list[dict]] = defaultdict(list)
    for chunk in chunked(sorted(channels), _LOOKUP_BATCH):
        clauses = [{"source": source, field: value} for source, field, value in chunk]
        projection = {"source": 1, "author": 1, "content_item_id": 1, "content.text": 1, "content.tags": 1}
        for row in collection.find({"$or": clauses}, projection=projection):
            grouped[row["content_item_id"]].append(row)
    return signatures_from_observations(grouped)
