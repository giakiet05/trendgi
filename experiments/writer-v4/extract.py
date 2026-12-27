"""Read what the trial needs from the lab series and write it to stdout as concatenated BSON; the lab database is only read.

Run inside the lab processor container: `docker exec -i overhaul-processor-1 python - < extract.py > trial.bson`.
"""

from __future__ import annotations

import os
import random
import sys

import bson
from pymongo import MongoClient

NAMESPACE = "v0924-prod"
SEED = 42
# The largest number of writings per topic that keeps the whole trial within 60 calls.
MAX_CALLS = 60


def pick_topics(topics: list[dict], written: dict[str, list[dict]]) -> list[str]:
    """Return the five topics with the longest timelines, then five random others."""

    ordered = sorted((topic for topic in topics if topic["_id"] in written), key=lambda topic: (-len(topic.get("events") or []), topic["_id"]))
    return [topic["_id"] for topic in ordered[:5]] + random.Random(SEED).sample(sorted(topic["_id"] for topic in ordered[5:]), 5)


def emit(collection: str, row: dict) -> None:
    """Write one row, tagged with its collection."""

    sys.stdout.buffer.write(bson.encode({"collection": collection, "row": row}))


def main() -> None:
    """Export the chosen topics with their posts, clusters and comments in every run that wrote them."""

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    topics = list(db["topics"].find({"namespace": NAMESPACE}, {"centroid": 0}))
    written: dict[str, list[dict]] = {}
    for row in db["topic_analyses"].find({"namespace": NAMESPACE}).sort("evaluated_at", 1):
        written.setdefault(row["topic_id"], []).append(row)
    chosen = pick_topics(topics, written)
    limit = max(limit for limit in range(1, MAX_CALLS) if sum(min(len(written[key]), limit) for key in chosen) <= MAX_CALLS)
    by_id = {topic["_id"]: topic for topic in topics}
    documents: set[str] = set()
    items: set[str] = set()
    for order, topic_id in enumerate(chosen):
        emit("old_topics", {**by_id[topic_id], "order": order})
        for row in written[topic_id][:limit]:
            emit("old_analyses", row)
            clusters = list(db["run_clusters"].find({"run_id": row["run_id"], "decision.topic_id": topic_id}, {"centroid": 0}))
            for cluster in clusters:
                emit("run_clusters", cluster)
                documents.update(cluster["representative_document_ids"])
            for member in db["run_documents"].find({"run_id": row["run_id"], "topic_id": topic_id}):
                emit("run_documents", member)
                documents.add(member["document_id"])
                items.add(member["content_item_id"])
    for row in db["item_documents"].find({"_id": {"$in": list(documents)}}, {"analysis_text": 1, "parts": 1}):
        emit("item_documents", row)
    for row in db["item_comments"].find({"_id": {"$in": list(items)}}):
        emit("item_comments", row)


main()
