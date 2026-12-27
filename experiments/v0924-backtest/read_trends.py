"""Pick the posts to read for every trend of a backtest series, and list its topics.

Runs inside the processor container and only reads MongoDB. The output holds post text, so it stays out of the
repository; `--ids-only` leaves the text out.

    docker exec -i overhaul-processor-1 python - <series> [--ids-only] < read_trends.py > reading.json
"""

from __future__ import annotations

import json
import os
import random
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta

from pymongo import MongoClient

DATABASE = "trend_overhaul"
SAMPLE = 14
OPENING = 220


def peak_run(sizes: Mapping[int, int]) -> int:
    """Return the run with the most posts, the earliest one on ties.

    Args:
        sizes: Posts of the last 24 hours per run number, for the runs since the trend opened.
    """

    return min(sizes, key=lambda number: (-sizes[number], number))


def sample_posts(ids: Sequence[str]) -> list[str]:
    """Draw the posts to read, the same ones every time.

    Args:
        ids: `run_documents` IDs of the topic's posts in the last 24 hours of the run.
    """

    ordered = sorted(ids)
    return random.Random(1).sample(ordered, min(SAMPLE, len(ordered)))


def day_posts(db, run_id: str, topic_id: str, evaluated_at: datetime) -> dict[str, str]:
    """Read the posts a topic held in one run that were published in the 24 hours before it, both ends included.

    Args:
        db: Lab database.
        run_id: Run.
        topic_id: Topic.
        evaluated_at: Evaluation time of the run.

    Returns:
        `document_id` per `run_documents` ID.
    """

    since = evaluated_at - timedelta(hours=24)
    return {row["_id"]: row["document_id"] for row in db.run_documents.find(
        {"run_id": run_id, "topic_id": topic_id, "published_at": {"$gte": since}}, {"document_id": 1})}


def main(name: str, ids_only: bool) -> None:
    """Print the trends with their sampled posts, the topics and the checks of one series.

    Args:
        name: Backtest series, which is also the topic namespace.
        ids_only: Leave the opening of each post out.
    """

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[DATABASE]
    run_ids = list(db.backtest_series.find_one({"name": name})["run_ids"])
    number = {run_id: index for index, run_id in enumerate(run_ids, 1)}
    at = {row["_id"]: row["evaluated_at"] for row in db.pipeline_runs.find({"_id": {"$in": run_ids}}, {"evaluated_at": 1})}
    topics = {row["_id"]: row for row in db.topics.find({"namespace": name})}
    observations: dict[str, dict[int, dict]] = {}
    for row in db.topic_observations.find({"run_id": {"$in": run_ids}}):
        observations.setdefault(row["topic_id"], {})[number[row["run_id"]]] = row
    checks = list(db.topic_checks.find({"run_id": {"$in": run_ids}}).sort([("run_id", 1), ("order", 1)]))
    trends = []
    for trend in db.trends.find({"namespace": name, "created_by_run_id": {"$in": run_ids}}).sort([("started_at", 1), ("_id", 1)]):
        opened, topic_id = number[trend["created_by_run_id"]], trend["topic_id"]
        held = {run: day_posts(db, run_ids[run - 1], topic_id, at[run_ids[run - 1]]) for run in range(opened, len(run_ids) + 1)}
        sizes = {run: len(posts) for run, posts in held.items()}
        entry = {"trend_id": trend["_id"], "topic_id": topic_id, "name": topics[topic_id]["name"], "opened_run": opened, "status": trend["status"],
                 "end_reason": trend.get("end_reason"), "sizes": sizes}
        if any(sizes.values()):
            run = peak_run(sizes)
            run_id = run_ids[run - 1]
            sample = [held[run][key] for key in sample_posts(list(held[run]))]
            texts = {row["_id"]: row.get("analysis_text") or "" for row in db.item_documents.find({"_id": {"$in": sample}}, {"analysis_text": 1})}
            outcome = next((row["outcome"] for row in checks if row["run_id"] == run_id and row["topic_id"] == topic_id and row["kind"] == "MATTER"), None)
            entry |= {"peak_run": run, "peak": sizes[run], "check_at_peak": outcome, "sample": sample}
            if not ids_only:
                entry["posts"] = [" ".join(texts.get(key, "").split())[:OPENING] for key in sample]
        trends.append(entry)
    listed = [{"topic_id": key, "name": row["name"], "subject": row.get("subject"), "matter": row.get("matter"), "status": row.get("status"),
               "runs": sorted(observations.get(key, {})), "peak": max((entry["posts_24h"] for entry in observations.get(key, {}).values()), default=0)}
              for key, row in topics.items()]
    json.dump({"series": name, "runs": len(run_ids), "trends": trends, "topics": listed,
               "checks": dict(Counter(f"{row['kind']} {row['outcome']}" for row in checks))}, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1], "--ids-only" in sys.argv[2:])
