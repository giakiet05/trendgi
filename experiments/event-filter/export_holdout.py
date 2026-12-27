"""Write the developments eight other topics of the lab series got in their first writings to stdout; the lab database is only read.

Run inside the lab processor container: `docker exec -i overhaul-processor-1 python - < export_holdout.py > holdout.json`.
"""

from __future__ import annotations

import json
import os
import random
import sys

from pymongo import MongoClient

NAMESPACE, SEED = "v0924-prod", 42
TOPICS, WRITINGS, MIN_WRITINGS = 8, 5, 4
# Topics of the writer trial, which the question was written on.
TRIAL = ("46b83db9", "7b19fc0f", "e5dad390", "cd284817", "1b5d9ebc", "f27694b6", "24cfadb8", "0374e283", "6057ad44", "546d50e9")


def main() -> None:
    """Export the chosen topics as `[{topic_id, subject, matter, writings: [[event, ...], ...], summaries}]`."""

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    written: dict[str, list[dict]] = {}
    for row in db["topic_analyses"].find({"namespace": NAMESPACE}, {"topic_id": 1, "new_events": 1, "summary": 1}).sort("evaluated_at", 1):
        written.setdefault(row["topic_id"], []).append(row)
    pool = sorted(key for key, rows in written.items() if len(rows) >= MIN_WRITINGS and not key.startswith(TRIAL))
    chosen = random.Random(SEED).sample(pool, TOPICS)
    topics = {row["_id"]: row for row in db["topics"].find({"_id": {"$in": chosen}}, {"subject": 1, "matter": 1})}
    json.dump([{"topic_id": key, "subject": topics[key]["subject"], "matter": topics[key]["matter"],
                "writings": [[{name: event[name] for name in ("date", "text", "major")} for event in row.get("new_events") or []]
                             for row in written[key][:WRITINGS]],
                "summaries": [row["summary"] for row in written[key][:WRITINGS]]} for key in chosen], sys.stdout, ensure_ascii=False)


main()
