"""Recompute what the ranking reads for every run of the two stored series. Read-only; prints JSON without post texts.

Runs inside the lab container through bundle.py. Per run: the topics with a trend still open, their numbers of the last 24
hours recounted from the stored posts, their scored posts, and every stored row whose numbers differ from the recount.
"""

from __future__ import annotations

import json
import os
import sys

from pymongo import MongoClient
from trend_processor.processing.engagement import (
    EngagedPost,
    post_scores,
    topic_engagement,
)
from trend_processor.processing.trend_rules import (
    OPEN_STATUSES,
    count_window,
    day_window,
)
from trend_processor.steps.trend_inputs import load_posts
from trend_processor.storage.observations import latest_metrics

DATABASE = "trend_overhaul"
SERIES = ("v0924-prod", "overhaul3-prod")


def export_run(db, run_id: str) -> dict:
    """Return the recount of one run.

    Args:
        db: Lab database.
        run_id: Run of a stored series.

    Returns:
        Evaluation time, coverage of the metrics, mismatching rows and the ranked topics.
    """

    at = db["pipeline_runs"].find_one({"_id": run_id}, {"evaluated_at": 1})["evaluated_at"]
    posts = load_posts(db, run_id)
    metrics = latest_metrics(db["item_observations"], sorted({row["content_item_id"] for row in posts.items}), at)
    scores = post_scores(EngagedPost(row["content_item_id"], row["source"], row["published_at"], found.read_at, found.interactions)
                         for row in posts.items if (found := metrics.get(row["content_item_id"])) and found.read_at is not None)
    start, end = day_window(at)
    coverage: dict[str, list[int]] = {}
    for row in posts.items:
        counted = coverage.setdefault(row["source"], [0, 0])
        counted[0] += 1
        counted[1] += row["content_item_id"] in scores
    rows = list(db["topic_observations"].find({"run_id": run_id}))
    names = {row["_id"]: row.get("name") for row in db["topics"].find({"_id": {"$in": [row["topic_id"] for row in rows]}}, {"name": 1})}
    differing, topics = [], []
    for row in rows:
        topic_id = row["topic_id"]
        counts = count_window(posts.topics.get(topic_id, []), at)
        if (counts.posts, counts.channels, dict(counts.sources)) != (row["posts_24h"], row["channels_24h"], row["sources_24h"]):
            differing.append(topic_id)
        if row["trend_status"] not in OPEN_STATUSES:
            continue
        own = posts.rows.get(topic_id, [])
        today = [post for post in own if start < post["published_at"] <= end]
        known = [metrics[post["content_item_id"]].interactions for post in own
                 if post["content_item_id"] in metrics and metrics[post["content_item_id"]].interactions is not None]
        engagement = topic_engagement((post["content_item_id"] for post in today), scores)
        topics.append({
            "id": topic_id, "name": names.get(topic_id), "status": row["trend_status"], "posts": counts.posts, "channels": counts.channels,
            "sources": dict(counts.sources), "score": engagement.score, "scored_posts": engagement.posts,
            "interactions_total": sum(known) if known else None,
            "day": [[post["content_item_id"], post["source"], post.get("channel"),
                     metrics[post["content_item_id"]].interactions if post["content_item_id"] in scores else None,
                     scores.get(post["content_item_id"])] for post in today]})
    return {"run_id": run_id, "at": at.isoformat(), "rows": len(rows), "differing": differing, "coverage": coverage, "topics": topics}


def main() -> None:
    """Print every run of both series as one JSON object."""

    client = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)
    db = client[DATABASE]
    result = {}
    for name in SERIES:
        run_ids = db["backtest_series"].find_one({"name": name}, {"run_ids": 1})["run_ids"]
        result[name] = []
        for index, run_id in enumerate(run_ids, 1):
            result[name].append(export_run(db, run_id))
            print(f"{name} {index}/{len(run_ids)}", file=sys.stderr)
    json.dump(result, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
