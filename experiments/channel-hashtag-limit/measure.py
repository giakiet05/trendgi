"""Compare channel signature hashtags from a channel's whole history with those from its newest posts only.

Replays the BUILD_DOCUMENTS batches of past runs on a read-only copy of the production data. For every batch it
counts the observations each method reads and the posts whose removed hashtags would differ.
"""

from __future__ import annotations

import json
import os
import sys
from collections import Counter, defaultdict

from pymongo import MongoClient
from trend_processor.preprocessing.cleaning import (
    channel_key,
    item_hashtags,
    signature_hashtags,
)

LIMITS = (100, 200, 300, 400, 500)
ROWS_PER_POST = 5
EMPTY: frozenset[str] = frozenset()


def limited(rows: list[tuple[str, str, frozenset[str]]], posts: int) -> tuple[frozenset[str], int]:
    """Return the signature from the newest `posts` distinct posts and how many rows were read.

    Args:
        rows: `(collected_at, item, hashtags)` of one channel, newest first.
        posts: Most distinct posts to count; at most `ROWS_PER_POST` times as many rows are read.
    """

    tags: dict[str, set[str]] = {}
    read = 0
    for _, item, found in rows[:posts * ROWS_PER_POST]:
        if item not in tags and len(tags) == posts:
            break
        read += 1
        tags.setdefault(item, set()).update(found)
    return signature_hashtags(tags.values()), read


def newest_only(rows: list[tuple[str, str, frozenset[str]]], posts: int) -> tuple[frozenset[str], int, int]:
    """Return the signature from the latest observation of the newest `posts` posts.

    An index covering channel, time and post finds those observations, so only one document per post is opened.

    Args:
        rows: `(collected_at, item, hashtags)` of one channel, newest first.
        posts: Most distinct posts to count.

    Returns:
        Signature, documents opened and index entries passed.
    """

    tags: dict[str, frozenset[str]] = {}
    entries = 0
    for _, item, found in rows:
        if len(tags) == posts:
            break
        entries += 1
        tags.setdefault(item, found)
    return signature_hashtags(tags.values()), len(tags), entries


def main() -> None:
    """Replay the newest runs of the copy and print one JSON line per run, then the totals."""

    runs_wanted = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    collection = MongoClient(os.environ["MONGODB_URI"])["trend_detection_prod"].item_observations
    runs = list(collection.aggregate([{"$group": {"_id": "$ingest_run_id", "at": {"$max": "$stored_at"}, "rows": {"$sum": 1}}},
                                      {"$sort": {"at": -1}}, {"$limit": runs_wanted}]))
    pool: dict[frozenset[str], frozenset[str]] = {}
    by_channel: dict[str, list] = defaultdict(list)
    batch: dict[str, set[str]] = defaultdict(set)
    ids = {run["_id"] for run in runs}
    for row in collection.find({}, {"source": 1, "author": 1, "content_item_id": 1, "collected_at": 1, "stored_at": 1, "ingest_run_id": 1,
                                    "content.text": 1, "content.tags": 1}, batch_size=5000):
        key = channel_key(row["source"], row.get("author"))
        if row["ingest_run_id"] in ids:
            batch[row["ingest_run_id"]].add(row["content_item_id"])
        if key is None:
            continue
        content = row.get("content") or {}
        tags = frozenset(item_hashtags(content.get("text"), content.get("tags")))
        by_channel[key].append((row["collected_at"], row["content_item_id"], pool.setdefault(tags, tags), row["stored_at"]))
    for rows in by_channel.values():
        rows.sort(key=lambda r: r[0], reverse=True)
    wanted = set().union(*batch.values())
    channel_of, own = {}, defaultdict(set)
    for key, rows in by_channel.items():
        for _, item, tags, _ in rows:
            if item in wanted:
                channel_of.setdefault(item, key)
                own[item] |= tags
    total: Counter[str] = Counter()
    for run in sorted(runs, key=lambda r: r["at"]):
        items = batch[run["_id"]]
        channels = {channel_of[item] for item in items if item in channel_of}
        out: Counter[str] = Counter(items=len(items), channels=len(channels))
        signatures: dict[object, dict[str, frozenset[str]]] = defaultdict(dict)
        for key in channels:
            rows = [r[:3] for r in by_channel[key] if r[3] <= run["at"]]
            whole: dict[str, set[str]] = defaultdict(set)
            for _, item, tags in rows:
                whole[item] |= tags
            signatures["full"][key] = signature_hashtags(whole.values())
            out["read_full"] += len(rows)
            out[f"read_full_{key.split(':')[0]}"] += len(rows)
            for limit in LIMITS:
                signatures[limit][key], read = limited(rows, limit)
                out[f"read_{limit}"] += read
                out[f"read_{limit}_{key.split(':')[0]}"] += read
                signatures[f"one_{limit}"][key], opened, entries = newest_only(rows, limit)
                out[f"read_one_{limit}"] += opened
                out[f"index_one_{limit}"] += entries
            out[f"signatures_{key.split(':')[0]}"] += bool(signatures["full"][key])
            out[f"channels_{key.split(':')[0]}"] += 1
            out[f"tagged_rows_{key.split(':')[0]}"] += sum(bool(tags) for _, _, tags in rows)
        for item in items:
            key = channel_of.get(item)
            removed = own[item] & signatures["full"].get(key, EMPTY)
            out["posts_cleaned_full"] += bool(removed)
            for limit in (*LIMITS, *(f"one_{limit}" for limit in LIMITS)):
                other = own[item] & signatures[limit].get(key, EMPTY)
                out[f"differs_{limit}"] += removed != other
                out[f"differs_{limit}_{(key or 'none').split(':')[0]}"] += removed != other
                out[f"kept_more_{limit}"] += bool(removed - other)
                out[f"removed_more_{limit}"] += bool(other - removed)
        total.update(out)
        print(json.dumps({"run": str(run["_id"]), "at": str(run["at"]), **out}))
    print(json.dumps({"total": dict(total)}))


if __name__ == "__main__":
    main()
