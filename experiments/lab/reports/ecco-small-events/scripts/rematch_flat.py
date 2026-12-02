"""Replay MATCH_TOPICS with other join rules over stored lab series and score topics against the trend labels.

Clustering is read from the series (`run_documents`, `run_clusters`) and is the same for every setting; only
the matching changes. Matching is the pipeline's (`sticky.guarded_replay`: shared items, many-to-one join,
merge guard 30 items / 30%). Read only; scores per setting and seed go to one JSON file. Trend detection is
not replayed (labels are scored like the lab, 42 checks).

    python rematch_flat.py --series flat-mcs50 --seeds 42,43,44 --output /output/rematch-flat-mcs50.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "/gt")
from pymongo import MongoClient  # noqa: E402

from trend_processor.rematch import load_clusters  # noqa: E402
from trend_processor.sticky import GuardSetting, guarded_replay, stored_rows  # noqa: E402
from trend_scoring import RunResult, load_expectations, parse_labels, score_series  # noqa: E402

LABELS = Path("/gt/sets/trend-labels-20261127")
WATCH = ("2026-11-03T05:00", "2026-11-03T11:00", "2026-11-03T17:00", "2026-11-03T23:00", "2026-11-04T05:00")
SETTINGS = {
    "deploy (join 0.5, cos 0.4)": GuardSetting(0.2, 0.5, 0.4, 30, 0.3),
    "join 0.7, cos 0.4": GuardSetting(0.2, 0.7, 0.4, 30, 0.3),
    "join 0.9, cos 0.4": GuardSetting(0.2, 0.9, 0.4, 30, 0.3),
    "join 0.5, cos 0.6": GuardSetting(0.2, 0.5, 0.6, 30, 0.3),
    "no join (one-to-one)": GuardSetting(0.2, None, None, 30, 0.3),
}


def score(rows_by_run: dict, runs: list, present: dict, labels: dict, expectations: dict) -> dict:
    """Score one matching outcome: label checks, ARI, topics per run and where ECCO lands."""

    results, topics_per_run, ecco = [], [], {}
    ecco_items = {item for item, label in labels.items() if label.label == "ecco"}
    for run in runs:
        rows = rows_by_run.get(run.run_id, [])
        topic_of = {row["content_item_id"]: row["topic_id"] for row in rows}
        results.append(RunResult(run.run_id, run.evaluated_at, present[run.run_id], topic_of))
        topics_per_run.append(len(set(topic_of.values())))
        stamp = run.evaluated_at.strftime("%Y-%m-%dT%H:%M")
        if stamp in WATCH:
            sizes = Counter(topic_of.values())
            hits = Counter(topic_of[item] for item in ecco_items if item in topic_of)
            ecco[stamp] = [f"{count}/{sizes[topic]}" for topic, count in hits.most_common(2)]
    report = score_series(labels, results, None, expectations)
    by_label = report["trends_by_label"]
    return {"percent": report["expectations_met"]["percent"], "labels_all_met": report["expectations_met"]["labels_all_met"],
            "ari": report["partition"]["ari"], "topics_last20": round(statistics.mean(topics_per_run[-20:]), 1),
            "labels": {name: {"coverage": row["coverage"], "purity": row["purity"], "fragments": row["fragments"]}
                       for name, row in by_label.items()},
            "ecco_by_run": ecco}


def main() -> int:
    """Replay every setting on every seed of the series and write the scores."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", required=True)
    parser.add_argument("--seeds", default="42,43,44")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
    labels = parse_labels([json.loads(line) for line in (LABELS / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()])
    expectations = load_expectations(LABELS / "expectations.json")
    out: dict = defaultdict(dict)
    for seed in args.seeds.split(","):
        run_ids = [json.loads(line)["run_id"] for line in open(f"/output/{args.series}-s{seed}/runs.jsonl") if line.strip()]
        runs = load_clusters(db, run_ids)
        present = {run_id: frozenset(row["content_item_id"] for row in db.run_documents.find({"run_id": run_id}, {"content_item_id": 1}))
                   for run_id in run_ids}
        out["stored"][seed] = score(stored_rows(db, run_ids), runs, present, labels, expectations)
        for name, setting in SETTINGS.items():
            out[name][seed] = score(guarded_replay(runs, setting).rows, runs, present, labels, expectations)
        print(json.dumps({"seed": seed, "done": True}), flush=True)
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
