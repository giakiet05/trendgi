"""Replay MATCH_TOPICS decisions on a frozen production fixture with and without split anchors (v0.9.1 plan 3.7).

For every run of the fixture, candidates and their members are rebuilt exactly as `candidate_topics` and
`topic_members` see them from the stored state before that run, then `match_by_shared_items` is called twice:
with the deployed parameters and with `anchors=topic_anchors(...)`. Each run is replayed independently against the
stored history (no counterfactual chaining), which isolates the per-run decision the anchors change.

Usage (inside a processor image with this worktree's `src` on PYTHONPATH):
    python replay_anchors.py --mongo mongodb://lab-mongo:27017 --database fixture_prod_20261205 --output out.json
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import numpy as np
from collections import Counter

from pymongo import MongoClient

from trend_processor.processing.embedding import from_binary
from trend_processor.processing.matching import CandidateTopic, match_by_shared_items
from trend_processor.steps.match_topics import topic_anchors, topic_members

logger = logging.getLogger("replay_anchors")


def candidates_before(db, run: dict, max_age_hours: int, run_filter: dict) -> list[CandidateTopic]:
    """Rebuild the candidate topics of `run` from stored assignments of earlier fixture runs.

    Args:
        db: Fixture database.
        run: Pipeline run document.
        max_age_hours: Candidate age limit.
        run_filter: Selects the runs of the same series.

    Returns:
        Candidates with their latest member run before `run`.
    """

    # Runs store no evaluated_at; run IDs are UUIDv7, so ID order is time order. The fixture spans less than the
    # 720-hour age limit, so every earlier fixture run is in range.
    earlier = {row["_id"]: row["_id"] for row in db.pipeline_runs.find({**run_filter, "_id": {"$lt": run["_id"]}}, {"_id": 1})}
    latest: dict[str, str] = {}
    for row in db.topic_assignments.aggregate([
        {"$match": {"run_id": {"$in": list(earlier)}}},
        {"$group": {"_id": {"topic": "$topic_id", "run": "$run_id"}}},
    ]):
        topic, run_id = row["_id"]["topic"], row["_id"]["run"]
        if topic not in latest or earlier[run_id] > earlier[latest[topic]]:
            latest[topic] = run_id
    return [CandidateTopic(topic, np.zeros(1, dtype=np.float32), member_run) for topic, member_run in sorted(latest.items())]


def changed_labels(base: dict[int, str], anch: dict[int, str]) -> list[int]:
    """Cluster labels whose topic differs between the two matchings."""

    return [label for label in base if base[label] != anch[label]]


def cluster_view(label, clusters, topic_items, anchor_items, stored, names, run_id, majority) -> dict | None:
    """Describe one cluster against a topic: size, shared items, anchors held, run name and ground-truth majority."""

    if label is None:
        return None
    items = clusters[label]
    return {"label": label, "size": len(items), "shared": len(items & topic_items), "anchors_held": len(items & anchor_items),
            "name_in_run": names.get((stored.get(label), run_id)), "gt": majority(items)}


def main() -> None:
    """Replay every fixture run and write the decisions that differ."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--mongo", default=None, help="MongoDB URI; defaults to PROCESSOR_MONGODB_URI.")
    parser.add_argument("--database", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--labels", default=None, help="Ground-truth labels.jsonl (content_item_id -> label) to judge changes.")
    parser.add_argument("--namespace", default=None, help="Backtest series namespace; omitted for a live fixture.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = MongoClient(args.mongo or os.environ["PROCESSOR_MONGODB_URI"])[args.database]
    run_filter = {"parameters.topic_namespace": args.namespace} if args.namespace else {}
    runs = list(db.pipeline_runs.find(run_filter).sort("_id", 1))
    names = {(row["topic_id"], row["run_id"]): row.get("name") for row in db.topic_analyses.find({}, {"topic_id": 1, "run_id": 1, "name": 1})}
    gt: dict[str, str] = {}
    if args.labels:
        with open(args.labels, encoding="utf-8") as handle:
            for line in handle:
                row = json.loads(line)
                if not row.get("unsure"):
                    gt[row["content_item_id"]] = row["label"]

    def majority(items: set[str]) -> str | None:
        """Most common non-noise ground-truth label of `items` with its share, or None."""

        counts = Counter(gt[item] for item in items if item in gt and gt[item] != "noise")
        if not counts:
            return None
        label, count = counts.most_common(1)[0]
        return f"{label} {count}/{len(items)}"

    def topic_name(topic_id: str, member_run: str | None) -> str | None:
        """Latest analyzed name of a topic at or before its member run."""

        row = db.topic_analyses.find_one({"topic_id": topic_id, **({"run_id": {"$lte": member_run}} if member_run else {})},
                                         sort=[("run_id", -1)], projection={"name": 1})
        return row.get("name") if row else None

    report = {"runs": [], "topic_changes": [], "totals": Counter()}
    for run in runs[1:]:
        params = run["parameters"]
        candidates = candidates_before(db, run, int(params["max_item_age_hours"]), run_filter)
        members = topic_members(db, candidates)
        anchors = topic_anchors(db, candidates)
        rows = list(db.run_documents.find({"run_id": run["_id"], "cluster_label": {"$gte": 0}},
                                          {"cluster_label": 1, "content_item_id": 1}))
        clusters: dict[int, set[str]] = {}
        for row in rows:
            clusters.setdefault(row["cluster_label"], set()).add(row["content_item_id"])
        recency = {candidate.id: candidate.member_run_id for candidate in candidates}
        kwargs = dict(min_overlap=params["topic_match_min_overlap"], run_id=run["_id"],
                      min_topic_share=params.get("topic_match_min_topic_share", 0.0), recency=recency)
        base = {match.label: match.topic_id for match in match_by_shared_items(clusters, members, **kwargs)}
        anch = {match.label: match.topic_id for match in match_by_shared_items(clusters, members, anchors=anchors, **kwargs)}
        stored = {}
        for row in db.topic_assignments.aggregate([{"$match": {"run_id": run["_id"]}},
                                                   {"$group": {"_id": "$topic_id", "doc": {"$first": "$content_item_id"}}}]):
            for label, items in clusters.items():
                if row["doc"] in items:
                    stored[label] = row["_id"]
        reproduced = sum(stored.get(label) == base[label] for label in base)
        changed = []
        for label in sorted(base):
            if base[label] == anch[label]:
                continue
            def describe(topic_id: str) -> dict:
                previous = members.get(topic_id)
                return {"topic_id": topic_id, "existing": previous is not None,
                        "name_before": next((names[(topic_id, r)] for r in [recency.get(topic_id)] if (topic_id, r) in names), None),
                        "shared": len(clusters[label] & previous) if previous else 0,
                        "anchors_held": len(clusters[label] & anchors.get(topic_id, set()))}
            stored_name = names.get((stored.get(label), run["_id"]))
            changed.append({"label": label, "size": len(clusters[label]), "cluster_name_in_run": stored_name,
                            "baseline": describe(base[label]), "anchors": describe(anch[label])})
        for topic_id in sorted({base[label] for label in changed_labels(base, anch)} | {anch[label] for label in changed_labels(base, anch)}):
            if topic_id not in members:
                continue
            before = next((label for label, topic in base.items() if topic == topic_id), None)
            after = next((label for label, topic in anch.items() if topic == topic_id), None)
            if before == after:
                continue
            report["topic_changes"].append({
                "run_id": run["_id"], "topic_id": topic_id, "topic_name": topic_name(topic_id, recency.get(topic_id)),
                "topic_items": len(members[topic_id]), "anchors": len(anchors.get(topic_id, ())),
                "anchors_gt": majority(anchors.get(topic_id, set())), "topic_gt": majority(members[topic_id]),
                "baseline_cluster": cluster_view(before, clusters, members[topic_id], anchors.get(topic_id, set()), stored, names, run["_id"], majority),
                "anchor_cluster": cluster_view(after, clusters, members[topic_id], anchors.get(topic_id, set()), stored, names, run["_id"], majority),
            })
        report["runs"].append({"run_id": run["_id"], "scheduled_for": str(run.get("scheduled_for")),
                               "clusters": len(clusters), "baseline_reproduces_stored": f"{reproduced}/{len(base)}",
                               "changed": changed})
        report["totals"]["runs"] += 1
        report["totals"]["clusters"] += len(clusters)
        report["totals"]["changed_clusters"] += len(changed)
        report["totals"]["reproduced"] += reproduced
        print(run["_id"], len(clusters), "reproduced", reproduced, "changed", len(changed))
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2, default=str)


if __name__ == "__main__":
    main()
