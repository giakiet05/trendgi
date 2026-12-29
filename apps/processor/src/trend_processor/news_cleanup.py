"""Delete News observations that repeat the one before them.

Until 26/12/2026 the News scraper sent every article of a feed again on each crawl, so most of its stored history says
nothing new. An observation goes only when everything Preprocessing and the dashboard read from it equals the previous
one; the first, the latest and every changed one stay, and so do those a document or item points to.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, UpdateOne
from pymongo.database import Database

from trend_processor.preprocessing.selection import observation_order, parse_utc
from trend_processor.storage.mongo import DOCUMENTS, ITEMS, OBSERVATIONS

logger = logging.getLogger("trend_processor.news_cleanup")

SOURCE = "news"
ITEMS_PER_BATCH = 200
# An observation without a change in any of these repeats the previous one.
COMPARED_FIELDS = ("content", "published_at", "author", "discovery", "url", "content_type", "metrics")


def repeated_observations(history: Sequence[dict], referenced: set[str], cutoff: datetime) -> list[dict]:
    """Return the observations of one item that can go.

    Args:
        history: Every observation of the item, in any order.
        referenced: Observation IDs a document or item points to.
        cutoff: Observations collected at or after this time stay.

    Returns:
        Observations equal to the one collected just before them, except the latest, referenced and recent ones and
        those found by a keyword search, whose crawls are counted one by one.
    """

    ordered = sorted(history, key=observation_order)
    return [current for previous, current in zip(ordered, ordered[1:-1], strict=False)
            if current["_id"] not in referenced and parse_utc(current["collected_at"]) < cutoff
            and not (current.get("discovery") or {}).get("query")
            and all(current.get(field) == previous.get(field) for field in COMPARED_FIELDS)]


def _item_batches(db: Database, after: str | None) -> Iterator[list[str]]:
    """Yield News item IDs in ID order, reading each batch only when the previous one is done."""

    while True:
        clause = {"source": SOURCE, **({"_id": {"$gt": after}} if after else {})}
        batch = [row["_id"] for row in db[ITEMS].find(clause, projection={"_id": 1}).sort("_id", ASCENDING).limit(ITEMS_PER_BATCH)]
        if not batch:
            return
        yield batch
        after = batch[-1]


def _referenced(db: Database, item_ids: Sequence[str]) -> set[str]:
    """Return the observation IDs that documents and items of a batch point to."""

    found = {row.get("latest_observation_id") for row in db[ITEMS].find({"_id": {"$in": list(item_ids)}}, projection={"latest_observation_id": 1})}
    for row in db[DOCUMENTS].find({"content_item_id": {"$in": list(item_ids)}}, projection={"observation_id": 1, "parts.sources": 1}):
        found.add(row.get("observation_id"))
        found.update(((row.get("parts") or {}).get("sources") or {}).values())
    return found - {None}


def clean_news_history(db: Database, *, delete: bool, keep_days: int = 2, after: str | None = None, pause_seconds: float = 0.2,
                       now: datetime | None = None, sleep: Callable[[float], None] = time.sleep) -> dict[str, object]:
    """Count or delete repeated News observations, a batch of items at a time.

    Every batch is complete in itself, so the command can be stopped at any time and run again. Run it while no
    pipeline run is active, because the item counters are recomputed from what is stored.

    Args:
        db: Processor database.
        delete: Delete; False only counts.
        keep_days: Observations of the last days stay, because a retried run finds its posts by their Kafka offsets.
        after: Continue after this item ID, as printed by the progress log.
        pause_seconds: Rest between batches that deleted something, so other readers of MongoDB keep working.
        now: Reference time for `keep_days`; defaults to the current time.
        sleep: Pause function (replaceable in tests).

    Returns:
        Counters: items, observations, repeated (deleted or deletable), repeated_bytes (uncompressed),
        items_with_repeats, counters_corrected; and last_item_id.
    """

    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=keep_days)
    counts = dict.fromkeys(("items", "observations", "repeated", "repeated_bytes", "items_with_repeats", "counters_corrected"), 0)
    last: str | None = after
    projection = {"collected_at": 1, "kafka": 1, "content_item_id": 1, "bytes": {"$bsonSize": "$$ROOT"}, **dict.fromkeys(COMPARED_FIELDS, 1)}
    for number, item_ids in enumerate(_item_batches(db, after), start=1):
        histories: dict[str, list[dict]] = defaultdict(list)
        for row in db[OBSERVATIONS].aggregate([{"$match": {"content_item_id": {"$in": item_ids}, "source": SOURCE}}, {"$project": projection}]):
            histories[row["content_item_id"]].append(row)
        referenced = _referenced(db, item_ids)
        repeated = {item_id: rows for item_id, history in histories.items() if (rows := repeated_observations(history, referenced, cutoff))}
        ids = [row["_id"] for rows in repeated.values() for row in rows]
        counts["items"] += len(item_ids)
        counts["observations"] += sum(len(history) for history in histories.values())
        counts["repeated"] += len(ids)
        counts["repeated_bytes"] += sum(row["bytes"] for rows in repeated.values() for row in rows)
        counts["items_with_repeats"] += len(repeated)
        if delete:
            if ids:
                db[OBSERVATIONS].delete_many({"_id": {"$in": ids}, "source": SOURCE})
            # Every item of the batch, so a run stopped between the two writes is repaired by the next one.
            counts["counters_corrected"] += db[ITEMS].bulk_write([
                UpdateOne({"_id": item_id}, {"$set": {"observation_count": len(history) - len(repeated.get(item_id, ()))}})
                for item_id, history in histories.items()], ordered=False).modified_count if histories else 0
            if ids:
                sleep(pause_seconds)
        last = item_ids[-1]
        if number % 25 == 0:
            logger.info("news history %s: %d items, %d repeated observations, continue with --after %s",
                        "cleaned" if delete else "counted", counts["items"], counts["repeated"], last)
    return {**counts, "last_item_id": last}
