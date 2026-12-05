"""Run the real MATCH_TOPICS step for one production run on a rebuilt pre-run state (v0.9.1 plan 3.7 smoke test).

The fixture holds the state after the latest run, so this script rebuilds what MATCH_TOPICS saw before `--run`:
topics as of their latest appearance in earlier fixture runs (last run, last_seen_at and centroid of the cluster
that held them), earlier assignments and run clusters, and the run's own selected documents and clusters. It then
calls `MatchTopicsStep` with the run's stored parameters and prints where the given probe items went.

Usage (processor image of this branch, PYTHONPATH on its src):
    python e2e_match_fixture.py --source fixture_prod_20261205 --target e2e_match_01a23fda --run <run-id>
        --probe <topic-id> [--probe ...]
"""

from __future__ import annotations

import argparse
import json
import uuid
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone

from bson.binary import Binary
from pymongo import MongoClient

from trend_processor.config import Settings
from trend_processor.steps.base import StepContext
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.worker.schemas import JobInput


def aware(value):
    """Return stored run parameters with naive datetimes read back as UTC ISO strings."""

    if isinstance(value, dict):
        return {key: aware(item) for key, item in value.items()}
    if isinstance(value, list):
        return [aware(item) for item in value]
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value


def main() -> None:
    """Rebuild the pre-run state, run MATCH_TOPICS and report probe topics."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--mongo", default="mongodb://lab-mongo:27017")
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--probe", action="append", default=[])
    args = parser.parse_args()
    client = MongoClient(args.mongo)
    source, target = client[args.source], client[args.target]
    client.drop_database(args.target)
    run = source.pipeline_runs.find_one({"_id": args.run})
    earlier = [row["_id"] for row in source.pipeline_runs.find({"_id": {"$lt": args.run}}, {"_id": 1}).sort("_id", 1)]
    evaluated_at = source.run_documents.find_one({"run_id": args.run})["evaluated_at"]
    target.pipeline_runs.insert_many(source.pipeline_runs.find({"_id": {"$in": earlier + [args.run]}}))
    for collection in ("run_clusters", "topic_assignments"):
        rows = list(source[collection].find({"run_id": {"$in": earlier}}))
        if rows:
            target[collection].insert_many(rows)
    target.run_clusters.insert_many(source.run_clusters.find({"run_id": args.run}))
    target.run_documents.insert_many(source.run_documents.find({"run_id": args.run}))
    # Topics as they stood before the run: latest earlier appearance and that cluster's centroid.
    order = {run_id: index for index, run_id in enumerate(earlier)}
    last: dict[str, str] = {}
    for row in source.topic_assignments.aggregate([{"$match": {"run_id": {"$in": earlier}}},
                                                   {"$group": {"_id": {"t": "$topic_id", "r": "$run_id"}, "doc": {"$first": "$document_id"}}}]):
        topic, run_id = row["_id"]["t"], row["_id"]["r"]
        if topic not in last or order[run_id] > order[last[topic]]:
            last[topic] = run_id
    seen_at = {run_id: source.run_documents.find_one({"run_id": run_id})["evaluated_at"] for run_id in set(last.values())}
    topics = []
    for topic in source.topics.find({"_id": {"$in": sorted(last)}}):
        run_id = last[topic["_id"]]
        document = source.topic_assignments.find_one({"run_id": run_id, "topic_id": topic["_id"]}, {"document_id": 1})
        label = source.run_documents.find_one({"run_id": run_id, "document_id": document["document_id"]}, {"cluster_label": 1})
        cluster = source.run_clusters.find_one({"run_id": run_id, "label": label["cluster_label"]}) if label else None
        topics.append({"_id": topic["_id"], "identity_key": topic["identity_key"], "embedding_model": topic.get("embedding_model"),
                       "namespace": None, "created_at": topic["created_at"], "created_by_run_id": topic.get("created_by_run_id"),
                       "last_run_id": run_id, "last_seen_at": seen_at[run_id], "lifecycle_status": "ACTIVE",
                       "centroid": Binary(bytes(cluster["centroid"])) if cluster else topic["centroid"],
                       "analysis": topic.get("analysis"), "name": topic.get("name")})
    target.topics.insert_many(topics)

    settings = Settings.from_env()
    settings = replace(settings, mongo=replace(settings.mongo, uri=args.mongo, database=args.target))
    parameters = aware(run["parameters"])
    job_input = JobInput.model_validate({"kind": "INGEST", "evaluated_at": evaluated_at.isoformat() + "+00:00", "parameters": parameters})
    counts = MatchTopicsStep(settings)(job_input, StepContext(job_id=str(uuid.uuid4()), run_id=args.run)).counts
    print(json.dumps({"counts": counts}, default=str))
    for prefix in args.probe:
        probe = source.topics.find_one({"_id": {"$regex": "^" + prefix}}, {"_id": 1})["_id"]
        items = {row["content_item_id"] for row in target.topic_assignments.find({"run_id": last.get(probe), "topic_id": probe})}
        moved = Counter(row["topic_id"] for row in target.topic_assignments.find({"run_id": args.run, "content_item_id": {"$in": sorted(items)}}))
        stored = target.topics.find_one({"_id": probe}, {"lifecycle_status": 1, "absorbed_into": 1, "last_run_id": 1})
        print(json.dumps({"probe": probe, "name": (stored and source.topics.find_one({"_id": probe}, {"analysis.name": 1}).get("analysis", {}).get("name")),
                          "continued": stored.get("last_run_id") == args.run, "lifecycle_status": stored.get("lifecycle_status"),
                          "absorbed_into": stored.get("absorbed_into"), "items_now_in": moved.most_common(3)}, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
