"""Fingerprint everything the pipeline derives from News history, to compare a copy before and after the cleanup.

Usage: fingerprint.py OUTPUT. Reads the database named in MONGO only.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

from pymongo import MongoClient
from trend_processor.preprocessing.selection import build_document, summarize_item
from trend_processor.steps.batching import chunked
from trend_processor.storage.observations import (
    channel_signatures,
    observations_by_item,
)

BUILT_AT = datetime(2026, 12, 29, tzinfo=timezone.utc)


def digest(value: object) -> str:
    """Return a short hash of a JSON-like value."""

    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:20]


def main() -> None:
    """Write one fingerprint per News item, plus the channel signatures and totals of the other sources."""

    db = MongoClient(os.environ["MONGO"], tz_aware=True)["trend_detection_prod"]
    observations = db["item_observations"]
    item_ids = [row["_id"] for row in db["content_items"].find({"source": "news"}, projection={"_id": 1}).sort("_id", 1)]
    signatures = channel_signatures(observations, item_ids, 500)
    result: dict[str, object] = {"signatures": {key: sorted(tags) for key, tags in signatures.items()}, "items": {}}
    wrong_counts = 0
    for chunk in chunked(item_ids, 500):
        stored = {row["_id"]: row["observation_count"] for row in db["content_items"].find({"_id": {"$in": chunk}}, projection={"observation_count": 1})}
        for item_id, history in observations_by_item(observations, chunk).items():
            document = build_document(item_id, history, version="v3", run_id="check", built_at=BUILT_AT, signatures=signatures).document
            summary = summarize_item(item_id, history).fields
            wrong_counts += summary.pop("observation_count") != stored[item_id]
            found_by = sorted({digest(observation.get("discovery")) for observation in history})
            versions = sorted({digest([observation["content"], observation["published_at"], observation["author"]]) for observation in history})
            result["items"][item_id] = [digest(document), digest(summary), digest(found_by), digest(versions)]
    referenced = {row["observation_id"] for row in db["item_documents"].find({"source": "news"}, projection={"observation_id": 1})}
    present = sum(observations.count_documents({"_id": {"$in": chunk}}) for chunk in chunked(sorted(referenced), 1000))
    totals: dict[str, int] = defaultdict(int)
    for row in observations.aggregate([{"$group": {"_id": "$source", "n": {"$sum": 1}}}]):
        totals[row["_id"]] = row["n"]
    result |= {"observations": dict(sorted(totals.items())), "documents_pointing_nowhere": len(referenced) - present, "wrong_counts": wrong_counts}
    with open(sys.argv[1], "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False)
    print({key: value for key, value in result.items() if key not in ("items", "signatures")}, "items", len(result["items"]))


if __name__ == "__main__":
    main()
