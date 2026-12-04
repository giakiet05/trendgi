"""Replay MATCH_TOPICS with two-sided continuation over stored lab series and score topics (read only).

    python rematch_two_sided.py --series flat-mcs50 --output /output/rematch-two-sided-flat-mcs50.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, "/gt")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pymongo import MongoClient  # noqa: E402

from rematch_flat import LABELS, WATCH, score  # noqa: E402
from trend_processor.rematch import load_clusters  # noqa: E402
from trend_scoring import load_expectations, parse_labels  # noqa: E402
from two_sided import TwoSidedSetting, two_sided_replay  # noqa: E402

SETTINGS = {f"topic share {share:g}" + (" (deploy)" if share == 0 else ""): TwoSidedSetting(share) for share in (0.0, 0.1, 0.2, 0.3, 0.5)}


def ecco_ids(rows_by_run: dict, runs: list, ecco: set[str]) -> dict[str, str]:
    """Topic ID holding most ECCO items at each watched run (first 8 characters)."""

    out = {}
    for run in runs:
        stamp = run.evaluated_at.strftime("%Y-%m-%dT%H:%M")
        if stamp in WATCH:
            hits = Counter(row["topic_id"] for row in rows_by_run.get(run.run_id, []) if row["content_item_id"] in ecco)
            out[stamp] = hits.most_common(1)[0][0][:8] if hits else None
    return out


def main() -> int:
    """Replay every setting on every seed of the series and write the scores."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", required=True)
    parser.add_argument("--seeds", default="42,43,44")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    db = MongoClient(os.environ["LAB_MONGODB_URI"])["lab"]
    rows = [json.loads(line) for line in (LABELS / "labels.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    labels = parse_labels(rows)
    ecco = {row["content_item_id"] for row in rows if row["label"] == "ecco"}
    expectations = load_expectations(LABELS / "expectations.json")
    out: dict = defaultdict(dict)
    for seed in args.seeds.split(","):
        run_ids = [json.loads(line)["run_id"] for line in open(f"/output/{args.series}-s{seed}/runs.jsonl") if line.strip()]
        runs = load_clusters(db, run_ids)
        present = {run_id: frozenset(row["content_item_id"] for row in db.run_documents.find({"run_id": run_id}, {"content_item_id": 1}))
                   for run_id in run_ids}
        for name, setting in SETTINGS.items():
            replay = two_sided_replay(runs, setting).rows
            out[name][seed] = {**score(replay, runs, present, labels, expectations), "ecco_topic_ids": ecco_ids(replay, runs, ecco)}
        print(json.dumps({"series": args.series, "seed": seed}), flush=True)
    Path(args.output).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
