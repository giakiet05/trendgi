"""Write and read immutable `item_observations` documents."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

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
    """Engagement totals of one content item as known at one moment (plan v0.9.8 3.1).

    Attributes:
        interactions: Sum of likes, comments, shares, reposts, quotes and saves; None when unreported.
        views: View count; None when unreported.
        read_at: When the newest number inside `interactions` was read; None without interactions.
    """

    interactions: float | None = None
    views: int | None = None
    read_at: datetime | None = None


def _read_time(collected_at: str) -> datetime:
    """Parse `collected_at`; its precision differs per scraper, so the strings cannot be compared."""

    moment = datetime.fromisoformat(collected_at)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def latest_metrics(collection: Collection, item_ids: Sequence[str], until: datetime | None) -> dict[str, ItemMetrics]:
    """Return the interactions and views per content item as known at `until` (plan v0.8 3.5, v0.9.8 3.1).

    Interactions are likes + comments + shares + reposts + quotes + saves. A read often misses one of them, so each one
    comes from its own latest read that has a value. One that was never read adds nothing: Threads leaves out the likes
    of posts nobody liked. Views are tracked separately so total interactions never include views. Items without any
    reported metrics (News, failed reads) are omitted.

    Args:
        collection: `item_observations`.
        item_ids: Items to look up.
        until: Reads after this moment are ignored, so replaying a past run does not see later numbers; None
            reads everything stored.

    Returns:
        `ItemMetrics` per content item ID; items without metrics are absent.
    """

    latest: dict[str, dict[str, tuple[datetime, float]]] = {}
    for chunk in chunked(item_ids, _LOOKUP_BATCH):
        cursor = collection.find({"content_item_id": {"$in": chunk}, "metrics": {"$ne": None}},
                                 projection={"content_item_id": 1, "collected_at": 1, "metrics": 1})
        for row in cursor:
            read_at = _read_time(row["collected_at"])
            if until is not None and read_at > until:
                continue
            for name in (*INTERACTION_FIELDS, "views"):
                value = row["metrics"].get(name)
                if not isinstance(value, int | float) or isinstance(value, bool):
                    continue
                known = latest.setdefault(row["content_item_id"], {})
                if name not in known or read_at > known[name][0]:
                    known[name] = (read_at, value)
    result = {}
    for item, known in latest.items():
        reads = [known[name] for name in INTERACTION_FIELDS if name in known]
        result[item] = ItemMetrics(
            interactions=float(sum(value for _, value in reads)) if reads else None,
            views=int(known["views"][1]) if "views" in known else None,
            read_at=max(read_at for read_at, _ in reads) if reads else None,
        )
    return result


def latest_interactions(collection: Collection, item_ids: Sequence[str], until: datetime | None = None) -> dict[str, float]:
    """Return the interactions of each item as known at `until` (plan v0.8 3.5); see `latest_metrics`.

    Args:
        collection: `item_observations`.
        item_ids: Items to look up.
        until: Reads after this moment are ignored; None reads everything stored.

    Returns:
        Interactions per item; items without metrics (News, failed reads) are absent.
    """

    return {
        item: metrics.interactions
        for item, metrics in latest_metrics(collection, item_ids, until).items()
        if metrics.interactions is not None
    }
