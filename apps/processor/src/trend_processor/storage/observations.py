"""Write and read immutable `item_observations` documents."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pymongo.collection import Collection
from pymongo.errors import BulkWriteError

from trend_processor.offsets import OffsetRange
from trend_processor.preprocessing.cleaning import (
    channel_key,
    ocr_lines,
    signature_hashtags,
    signatures_from_observations,
)
from trend_processor.preprocessing.selection import latest_observation
from trend_processor.steps.batching import chunked
from trend_processor.storage.ocr import item_images, ocr_text, stored_ocr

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


def _channel_observations(collection: Collection, item_ids: Sequence[str], projection: dict) -> dict[str, list[dict]]:
    """Load every stored observation of the channels that published one of the given items.

    Args:
        collection: `item_observations`.
        item_ids: Items about to be built.
        projection: Fields to load besides `source`, `author` and `content_item_id`.

    Returns:
        Observations grouped by content item ID, across all items of those channels.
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
        for row in collection.find({"$or": clauses}, projection={"source": 1, "author": 1, "content_item_id": 1, **projection}):
            grouped[row["content_item_id"]].append(row)
    return grouped


def channel_ocr_signatures(collection: Collection, media_ocr: Collection, item_ids: Sequence[str],
                           identity_key: str) -> dict[str, frozenset[str]]:
    """Compute the OCR lines each channel prints on most of its images (watermarks, hotlines, page names).

    Like hashtag signatures, a line counts when it appears in at least `CHANNEL_HASHTAG_SHARE` of the channel's
    items with OCR text, and only channels with `CHANNEL_HASHTAG_MIN_ITEMS` such items get a signature.

    Args:
        collection: `item_observations`.
        media_ocr: `media_ocr`.
        item_ids: Items about to be built.
        identity_key: OCR identity whose stored results are read.

    Returns:
        Signature lines (case folded) per channel key; channels without a signature are omitted.
    """

    grouped = _channel_observations(collection, item_ids, {"collected_at": 1, "kafka": 1, "content.media": 1})
    latest = {item_id: latest_observation(history) for item_id, history in grouped.items()}
    images = {item_id: item_images(observation) for item_id, observation in latest.items()}
    texts = stored_ocr(media_ocr, [image.sha256 for found in images.values() for image in found], identity_key)
    lines_by_channel: dict[str, list[set[str]]] = defaultdict(list)
    for item_id, observation in latest.items():
        key = channel_key(observation["source"], observation.get("author"))
        lines = ocr_lines(ocr_text(images[item_id], texts))
        if key is not None and lines:
            lines_by_channel[key].append(lines)
    signatures = {key: signature_hashtags(sets) for key, sets in lines_by_channel.items()}
    return {key: lines for key, lines in signatures.items() if lines}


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

    return signatures_from_observations(_channel_observations(collection, item_ids, {"content.text": 1, "content.tags": 1}))


INTERACTION_FIELDS = ("likes", "comments", "shares", "reposts", "quotes", "saves")


@dataclass(frozen=True)
class ItemMetrics:
    """Latest observed engagement totals for one content item (plan v0.9.8 3.1).

    Attributes:
        interactions: Sum of likes, comments, shares, reposts, quotes and saves; None when unreported.
        views: View count; None when unreported.
    """

    interactions: float | None = None
    views: int | None = None


def latest_metrics(collection: Collection, item_ids: Sequence[str]) -> dict[str, ItemMetrics]:
    """Return the latest observed interactions and views per content item (plan v0.8 3.5, v0.9.8 3.1).

    Interactions are likes + comments + shares + reposts + quotes + saves; fields a source does not report are
    skipped. Views are tracked separately so total interactions never include views. Items without any reported
    metrics (News, failed reads) are omitted.

    Args:
        collection: `item_observations`.
        item_ids: Items to look up.

    Returns:
        Latest `ItemMetrics` per content item ID; items without metrics are absent.
    """

    latest_int: dict[str, tuple[str, float]] = {}
    latest_views: dict[str, tuple[str, int]] = {}
    for offset in range(0, len(item_ids), 1000):
        cursor = collection.find({"content_item_id": {"$in": list(item_ids[offset:offset + 1000])}, "metrics": {"$ne": None}},
                                 projection={"content_item_id": 1, "collected_at": 1, "metrics": 1})
        for row in cursor:
            metrics = row["metrics"]
            stamp = str(row.get("collected_at"))
            item = row["content_item_id"]
            values = [metrics.get(name) for name in INTERACTION_FIELDS]
            values = [value for value in values if isinstance(value, int | float) and not isinstance(value, bool)]
            if values and (item not in latest_int or stamp > latest_int[item][0]):
                latest_int[item] = (stamp, float(sum(values)))
            views = metrics.get("views")
            if isinstance(views, int | float) and not isinstance(views, bool):
                if item not in latest_views or stamp > latest_views[item][0]:
                    latest_views[item] = (stamp, int(views))
    all_items = set(latest_int) | set(latest_views)
    return {
        item: ItemMetrics(
            interactions=latest_int[item][1] if item in latest_int else None,
            views=latest_views[item][1] if item in latest_views else None,
        )
        for item in all_items
    }


def latest_interactions(collection: Collection, item_ids: Sequence[str]) -> dict[str, float]:
    """Return the interactions of each item's latest observation that reported metrics (plan v0.8 3.5).

    Interactions are likes + comments + shares + reposts + quotes + saves; fields a source does not report are
    skipped, and an observation reporting none of them counts as no metrics.

    Args:
        collection: `item_observations`.
        item_ids: Items to look up.

    Returns:
        Interactions per item; items without metrics (News, failed reads) are absent.
    """

    return {
        item: metrics.interactions
        for item, metrics in latest_metrics(collection, item_ids).items()
        if metrics.interactions is not None
    }
