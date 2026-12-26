"""Copy recent posts of a production snapshot into the measurement database.

Reads `SOURCE_URI` and writes `OVERHAUL_MONGODB_URI`. Only posts, their observations and their vectors are copied; documents are
rebuilt by a REPROCESS run and sessions, settings, notifications, feedback and traffic stay behind. Rows that already
exist in the target are left as they are.

    python copy_items.py FIRST_SEEN_FROM   (ISO time with an offset)
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Iterator
from datetime import datetime
from itertools import islice

from pymongo import InsertOne, MongoClient
from pymongo.collection import Collection
from pymongo.errors import BulkWriteError

BATCH = 1000
DUPLICATE_KEY = 11000
# multilingual-e5-large-instruct with the topic prompt, the encoder both databases use.
IDENTITY_KEY = "597763011bd251f5"


def batches(rows: Iterable, size: int = BATCH) -> Iterator[list]:
    """Split rows into lists of at most `size`."""

    iterator = iter(rows)
    while batch := list(islice(iterator, size)):
        yield batch


def insert_new(target: Collection, rows: list[dict]) -> int:
    """Insert rows whose key is free; return how many were inserted.

    Raises:
        BulkWriteError: For any failure other than an existing key.
    """

    if not rows:
        return 0
    try:
        return target.bulk_write([InsertOne(row) for row in rows], ordered=False).inserted_count
    except BulkWriteError as error:
        if any(entry["code"] != DUPLICATE_KEY for entry in error.details["writeErrors"]):
            raise
        return error.details["nInserted"]


def main() -> None:
    """Copy items first seen since the given time with everything the pipeline reads about them."""

    since = datetime.fromisoformat(sys.argv[1])
    source = MongoClient(os.environ["SOURCE_URI"], tz_aware=True)["trend_detection_prod"]
    target = MongoClient(os.environ["OVERHAUL_MONGODB_URI"], tz_aware=True)["trend_overhaul"]
    counts = dict.fromkeys(("content_items", "item_observations", "document_embeddings", "query_embeddings"), 0)
    seen = 0
    for items in batches(source["content_items"].find({"first_seen_at": {"$gte": since}})):
        ids = [item["_id"] for item in items]
        for item in items:
            item.pop("topic_membership", None)
        seen += len(ids)
        counts["content_items"] += insert_new(target["content_items"], items)
        for rows in batches(source["item_observations"].find({"content_item_id": {"$in": ids}})):
            for row in rows:
                # Offsets of another Kafka cluster must not collide with the ones stored here.
                row["kafka"]["topic"] = f"prod-{row['kafka']['topic']}"
            counts["item_observations"] += insert_new(target["item_observations"], rows)
        documents = [row["_id"] for row in source["item_documents"].find({"content_item_id": {"$in": ids}}, {"_id": 1})]
        keys = [f"{document}:{IDENTITY_KEY}" for document in documents]
        for rows in batches(source["document_embeddings"].find({"_id": {"$in": keys}})):
            counts["document_embeddings"] += insert_new(target["document_embeddings"], rows)
        print(seen, counts, flush=True)
    counts["query_embeddings"] = insert_new(target["query_embeddings"], list(source["query_embeddings"].find()))
    print("done", seen, counts)


if __name__ == "__main__":
    main()
