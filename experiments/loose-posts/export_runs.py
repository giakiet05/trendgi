"""Export what the simulation needs from one backtest series, without any post text.

Runs inside the processor container and only reads MongoDB. Prints gzipped JSON Lines: one `series` line, one line per
run in order, and with `--items` the topic of every selected item, for scoring against the labels of the 66k set.

    docker exec -i overhaul-processor-1 python - overhaul3-prod < export_runs.py > prod.jsonl.gz
"""

from __future__ import annotations

import gzip
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta

from pymongo import MongoClient
from trend_processor.processing.matching import BY_POST
from trend_processor.processing.review_rules import MATTER, RETURNED
from trend_processor.processing.sampling import pick

DATABASE = "trend_overhaul"
# The rules look at the last 24 hours and at the 24 hours before them.
COUNTED = timedelta(hours=48)


def stamp(moment: datetime | None) -> float | None:
    """Return a moment as epoch seconds, or None."""

    return moment.timestamp() if moment else None


def topic_posts(db, run_id: str, evaluated_at: datetime) -> tuple[dict[str, dict], dict[str, list[tuple[str, bool]]]]:
    """Read the posts every topic held in one run.

    Args:
        db: Lab database.
        run_id: Run.
        evaluated_at: Evaluation time T.

    Returns:
        Per topic the number of cluster and loose posts and the recent posts as `[source, channel, published, loose]`;
        and per topic its document IDs in order with whether each is loose.
    """

    topics: dict[str, dict] = defaultdict(lambda: {"cluster": 0, "loose": 0, "recent": []})
    documents: dict[str, list[tuple[str, bool]]] = defaultdict(list)
    for row in db.run_documents.find({"run_id": run_id, "topic_id": {"$ne": None}}, projection={
            "_id": 0, "document_id": 1, "source": 1, "channel": 1, "published_at": 1, "topic_id": 1, "assigned_by": 1}):
        loose, own = row["assigned_by"] == BY_POST, topics[row["topic_id"]]
        own["loose" if loose else "cluster"] += 1
        documents[row["topic_id"]].append((row["document_id"], loose))
        if evaluated_at - COUNTED < row["published_at"]:
            own["recent"].append([row["source"], row.get("channel"), stamp(row["published_at"]), int(loose)])
    return dict(topics), {topic_id: sorted(entries) for topic_id, entries in documents.items()}


def export_checks(db, run_id: str, documents: dict[str, list[tuple[str, bool]]], limit: int, seed: int) -> list[dict]:
    """Read the checks of one run and count the loose posts each matter check showed the language model.

    Args:
        db: Lab database.
        run_id: Run.
        documents: Document IDs per topic with whether each is loose.
        limit: Posts sampled per check.
        seed: Seed of the run.

    Returns:
        Checks in the order they were made. `sampled_loose` is None when the topic's posts changed after the check.
    """

    checks = []
    for row in db.topic_checks.find({"run_id": run_id, "undone_at": None}).sort("order", 1):
        check = {key: row[key] for key in ("kind", "topic_id", "other_topic_id", "outcome", "posts", "signals")}
        if row["kind"] == MATTER:
            before = (row.get("before") or {}).get("check") or {}
            own = documents.get(row["topic_id"], [])
            shift = 0 if RETURNED in row["signals"] else int(before.get("low_runs") or 0)
            loose = dict(own)
            sample = pick([document_id for document_id, _ in own], limit, seed + shift)
            check["sampled_loose"] = sum(loose[document_id] for document_id in sample) if len(own) == row["posts"] else None
        checks.append(check)
    return checks


def export_items(db, run_ids: list[str]) -> dict:
    """Read the topic of every selected item per run, with items replaced by their position in one list."""

    position: dict[str, int] = {}
    runs = {}
    for run_id in run_ids:
        rows = []
        for row in db.run_documents.find({"run_id": run_id}, projection={
                "_id": 0, "content_item_id": 1, "topic_id": 1, "assigned_by": 1, "excluded_reason": 1}):
            index = position.setdefault(row["content_item_id"], len(position))
            rows.append([index, row.get("topic_id"), int(row.get("assigned_by") == BY_POST), int(row.get("excluded_reason") is not None)])
        runs[run_id] = rows
    return {"type": "items", "ids": list(position), "runs": runs}


def main(name: str, with_items: bool) -> None:
    """Write one series to standard output.

    Args:
        name: Backtest series, which is also the topic namespace.
        with_items: Also write the topic of every selected item.
    """

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[DATABASE]
    series = db.backtest_series.find_one({"name": name}, projection={"run_ids": 1, "parameters": 1})
    run_ids, parameters = list(series["run_ids"]), series["parameters"]
    with gzip.open(sys.stdout.buffer, "wt", encoding="utf-8") as out:
        def write(row: dict) -> None:
            """Write one line."""

            out.write(json.dumps(row, ensure_ascii=False) + "\n")

        write({"type": "series", "name": name, "run_ids": run_ids, "parameters": parameters,
               "topics": {row["_id"]: row["name"] for row in db.topics.find({"namespace": name}, projection={"name": 1})},
               "trends": [{**{key: row.get(key) for key in ("_id", "topic_id", "created_by_run_id", "status", "end_reason", "ended_run_id",
                                                            "merged_into", "peak_posts", "low_streak")},
                           "started_at": stamp(row["started_at"])} for row in db.trends.find({"namespace": name, "created_by_run_id": {"$in": run_ids}})]})
        for run_id in run_ids:
            evaluated_at = db.pipeline_runs.find_one({"_id": run_id}, projection={"evaluated_at": 1})["evaluated_at"]
            topics, documents = topic_posts(db, run_id, evaluated_at)
            write({"type": "run", "run_id": run_id, "evaluated_at": stamp(evaluated_at), "topics": topics,
                   "checks": export_checks(db, run_id, documents, parameters["review"]["llm_sample_posts"], parameters["seed"]),
                   "clusters": [{"size": row["size"], **{key: (row.get("decision") or {}).get(key) for key in ("action", "topic_id", "one_story")}}
                                for row in db.run_clusters.find({"run_id": run_id}, projection={"size": 1, "decision": 1})],
                   "observations": [{key: row.get(key) for key in ("topic_id", "posts_24h", "previous_posts_24h", "channels_24h", "sources_24h", "posts",
                                                                   "loose_posts", "down_sources", "trend_id", "trend_status", "low_streak", "end_reason")}
                                    for row in db.topic_observations.find({"run_id": run_id})]})
        if with_items:
            write(export_items(db, run_ids))


if __name__ == "__main__":
    main(sys.argv[1], "--items" in sys.argv[2:])
