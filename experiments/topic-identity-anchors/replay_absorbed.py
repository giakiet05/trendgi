"""Count the topics `absorbed_topics` would mark per run on stored history (v0.9.1 plan 3.7 duplicates).

Each run is replayed against its stored assignments: candidates and their latest members are rebuilt as
`replay_anchors.candidates_before` does, and a candidate not written by the run whose items mostly moved into one
topic of the run counts as absorbed. Only topics that would still be ACTIVE (seen within 24 hours) are reported.

Usage:
    python replay_absorbed.py [--mongo URI] --database DB [--namespace NS] --output out.json
"""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter

from pymongo import MongoClient

from replay_anchors import candidates_before
import numpy as np

from trend_processor.processing.embedding import from_binary
from trend_processor.processing.matching import absorbed_topics, centred
from trend_processor.steps.match_topics import topic_members

ACTIVE_RUNS = 4  # 6-hourly runs within the 24-hour ACTIVE window


def main() -> None:
    """Replay every run and write the absorbed topics with names."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--mongo", default=None)
    parser.add_argument("--database", required=True)
    parser.add_argument("--namespace", default=None)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    db = MongoClient(args.mongo or os.environ["PROCESSOR_MONGODB_URI"])[args.database]
    run_filter = {"parameters.topic_namespace": args.namespace} if args.namespace else {}
    runs = list(db.pipeline_runs.find(run_filter).sort("_id", 1))
    order = {run["_id"]: index for index, run in enumerate(runs)}

    def name(topic_id: str) -> str | None:
        row = db.topic_analyses.find_one({"topic_id": topic_id}, sort=[("run_id", -1)], projection={"name": 1})
        return row.get("name") if row else None

    report = {"runs": [], "totals": Counter()}
    for index, run in enumerate(runs[1:], start=1):
        candidates = [candidate for candidate in candidates_before(db, run, 720, run_filter)
                      if index - order[candidate.member_run_id] <= ACTIVE_RUNS]
        members = topic_members(db, candidates)
        item_topic = {row["content_item_id"]: row["topic_id"] for row in db.topic_assignments.find({"run_id": run["_id"]})}
        absorbed = absorbed_topics(members, item_topic, set(item_topic.values()))
        # Centroids: the cluster of each run that holds most of a topic's items there; centred on this run's mean.
        run_rows = list(db.run_clusters.find({"run_id": run["_id"]}, {"label": 1, "centroid": 1}))
        mean = np.mean(np.stack([from_binary(bytes(row["centroid"])) for row in run_rows]), axis=0)

        def centroid_of(topic_id: str, run_id: str):
            doc = db.topic_assignments.find_one({"run_id": run_id, "topic_id": topic_id}, {"document_id": 1})
            if not doc:
                return None
            label = db.run_documents.find_one({"run_id": run_id, "document_id": doc["document_id"]}, {"cluster_label": 1})
            row = db.run_clusters.find_one({"run_id": run_id, "label": label["cluster_label"]}, {"centroid": 1}) if label else None
            return centred(from_binary(bytes(row["centroid"])), mean) if row else None

        member_run = {candidate.id: candidate.member_run_id for candidate in candidates}
        rows = []
        for topic_id, (holder, share) in absorbed.items():
            first, second = centroid_of(topic_id, member_run[topic_id]), centroid_of(holder, run["_id"])
            cos = None if first is None or second is None else round(float(first @ second), 3)
            rows.append({"topic_id": topic_id, "name": name(topic_id), "items": len(members[topic_id]),
                         "absorbed_into": holder, "into_name": name(holder), "share": share, "centred_cos": cos})
        report["runs"].append({"run_id": run["_id"], "active_candidates_not_seen": sum(c.id not in set(item_topic.values()) for c in candidates),
                               "absorbed": rows})
        report["totals"]["runs"] += 1
        report["totals"]["absorbed"] += len(rows)
        report["totals"]["not_seen"] += report["runs"][-1]["active_candidates_not_seen"]
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, default=str)
    print(dict(report["totals"]))


if __name__ == "__main__":
    main()
