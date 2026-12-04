"""Replay MATCH_TOPICS with the merge guard, item by item, over a finished backtest series (plan v0.9 section 3.5).

`trend-processor lab rematch` replays matching per cluster and has no merge guard, which moves single items
between topics. This script replays the pipeline's own functions (`match_by_shared_items`, then
`guard_merged_clusters`) over the series' stored clusters, keeping each topic's members per run, and scores
every setting against the trend label set. Nothing is written to MongoDB and no LLM is called.

Open trends come from the stored series: a topic is trending before run i when a trend on it was observed
open in run i-1. Replayed topic IDs equal the stored ones (UUIDv5 of run and cluster label) until a setting
moves items, so this is exact for the baseline and close for the variants.

Run inside the processor container (it holds the MongoDB settings), with this worktree's sources first:

    PYTHONPATH=/tmp/wt/src:/tmp/wt/ground-truth python /tmp/wt/replay_guard.py \
        --series bt-66k-v08-notx-r2 --labels /tmp/wt/labels --output /tmp/wt/out.json
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from trend_processor.config import Settings
from trend_processor.processing.lifecycle import OPEN_TREND_STATUSES
from trend_processor.processing.matching import guard_merged_clusters, match_by_shared_items
from trend_processor.rematch import StoredRun, load_clusters
from trend_processor.storage.mongo import connect
from trend_scoring import RunResult, load_expectations, parse_labels, score_series

logger = logging.getLogger("experiments.topic_rematch")


@dataclass(frozen=True)
class GuardSetting:
    """One matching configuration to replay.

    Attributes:
        name: Report label.
        min_overlap: `topic_match_min_overlap`.
        join_min_overlap: `topic_join_min_overlap`; None disables joins.
        join_min_cos: `topic_join_min_cos`.
        guard_min_items: `topic_guard_min_items`; 0 disables the share rule.
        guard_min_share: `topic_guard_min_share`.
        trend_min_items: Items a trending topic needs in a cluster to reclaim them; 0 disables the trend rule.
    """

    name: str
    min_overlap: float
    join_min_overlap: float | None
    join_min_cos: float | None
    guard_min_items: int
    guard_min_share: float
    trend_min_items: int = 0


@dataclass
class _Topic:
    """A replayed topic: its members at its latest appearance and when it was created and last seen."""

    items: frozenset[str]
    created_at: datetime
    last_seen: datetime
    last_run_id: str


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSON Lines file.

    Args:
        path: File path.

    Returns:
        Parsed rows.
    """

    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def trending_before(db, namespace: str, runs: list[StoredRun]) -> dict[str, set[str]]:
    """Return, per run ID, the topics that had an open trend after the previous run of the series.

    Args:
        db: Processor database.
        namespace: Trend namespace of the series.
        runs: Runs in increasing time.

    Returns:
        Trending topic IDs per run ID; the first run has none.
    """

    open_after: dict[str, set[str]] = defaultdict(set)
    run_ids = [run.run_id for run in runs]
    trend_ids = [row["_id"] for row in db["trends"].find({"namespace": namespace}, projection={"_id": 1})]
    for row in db["trend_observations"].find({"trend_id": {"$in": trend_ids}, "run_id": {"$in": run_ids}},
                                             projection={"run_id": 1, "topic_id": 1, "status": 1}):
        if row["status"] in OPEN_TREND_STATUSES:
            open_after[row["run_id"]].add(row["topic_id"])
    return {run.run_id: (open_after.get(runs[index - 1].run_id, set()) if index else set()) for index, run in enumerate(runs)}


def present_items(db, run_ids: list[str]) -> dict[str, frozenset[str]]:
    """Return the content items each run selected (clustered or not), as `evaluate_trends.load_run` does.

    Args:
        db: Processor database.
        run_ids: Runs of the series.

    Returns:
        Content item IDs per run ID.
    """

    present: dict[str, set[str]] = defaultdict(set)
    for row in db["run_documents"].find({"run_id": {"$in": run_ids}}, projection={"_id": 0, "run_id": 1, "content_item_id": 1}):
        present[row["run_id"]].add(row["content_item_id"])
    return {run_id: frozenset(items) for run_id, items in present.items()}


def replay(runs: list[StoredRun], setting: GuardSetting, trending: dict[str, set[str]]) -> dict[str, dict[str, str]]:
    """Replay MATCH_TOPICS with the merge guard over a series.

    Candidates follow `candidate_topics` (seen within the run's item-age limit, created no later than T);
    ownership follows the most recent appearance (`recency`), as MATCH_TOPICS orders by member run ID.

    Args:
        runs: Stored runs in increasing time.
        setting: Matching configuration.
        trending: Trending topic IDs per run ID.

    Returns:
        Topic ID per clustered content item, per run ID.
    """

    topics: dict[str, _Topic] = {}
    assigned_by_run: dict[str, dict[str, str]] = {}
    for run in runs:
        since = run.evaluated_at - timedelta(hours=run.max_item_age_hours)
        candidates = {topic_id: state for topic_id, state in topics.items()
                      if state.last_seen >= since and state.created_at <= run.evaluated_at}
        cluster_items = {cluster.label: frozenset(row["content_item_id"] for row in cluster.rows) for cluster in run.clusters}
        centroids = {cluster.label: cluster.centroid for cluster in run.clusters}
        topic_items = {topic_id: state.items for topic_id, state in candidates.items()}
        # Run IDs are UUIDv7, so the member run ID orders topics by their latest appearance, as in MATCH_TOPICS.
        recency = {topic_id: state.last_run_id for topic_id, state in candidates.items()}
        matches = match_by_shared_items(cluster_items, topic_items, min_overlap=setting.min_overlap, run_id=run.run_id,
                                        join_min_overlap=setting.join_min_overlap, join_min_cos=setting.join_min_cos,
                                        centroids=centroids, recency=recency)
        chosen = {match.label: match.topic_id for match in matches}
        guarded = guard_merged_clusters(cluster_items, topic_items, chosen, recency=recency,
                                        min_items=setting.guard_min_items, min_share=setting.guard_min_share,
                                        trending=trending.get(run.run_id, set()), trend_min_items=setting.trend_min_items)
        assigned: dict[str, str] = {}
        for label, items in cluster_items.items():
            moved = guarded.get(label, {})
            for item in items:
                assigned[item] = moved.get(item, chosen[label])
        members: dict[str, set[str]] = defaultdict(set)
        for item, topic_id in assigned.items():
            members[topic_id].add(item)
        for topic_id, items in members.items():
            created = topics[topic_id].created_at if topic_id in topics else run.evaluated_at
            topics[topic_id] = _Topic(frozenset(items), created, run.evaluated_at, run.run_id)
        assigned_by_run[run.run_id] = assigned
    return assigned_by_run


def orphaned_trends(runs: list[StoredRun], trending: dict[str, set[str]], assigned: dict[str, dict[str, str]]) -> dict:
    """Count runs where a topic with an open trend got no item at all: the trend shows 0 posts that run.

    Args:
        runs: Stored runs in increasing time.
        trending: Trending topic IDs per run ID.
        assigned: Replayed topic per item, per run ID.

    Returns:
        `orphan_runs` (trend-topic x run pairs with no item), `trend_runs` (all pairs) and the orphaned
        topics with their number of empty runs.
    """

    orphans: Counter[str] = Counter()
    total = 0
    for run in runs:
        present = set(assigned[run.run_id].values())
        for topic_id in trending.get(run.run_id, set()):
            total += 1
            if topic_id not in present:
                orphans[topic_id] += 1
    return {"orphan_runs": sum(orphans.values()), "trend_runs": total, "orphan_topics": dict(orphans.most_common())}


def baseline_agreement(db, runs: list[StoredRun], assigned: dict[str, dict[str, str]]) -> float:
    """Return the share of stored assignments the baseline replay reproduces (sanity check of the replay).

    Args:
        db: Processor database.
        runs: Stored runs.
        assigned: Replayed topic per item, per run ID.

    Returns:
        Share of stored (run, item) assignments with the same topic in the replay.
    """

    same = total = 0
    for row in db["topic_assignments"].find({"run_id": {"$in": [run.run_id for run in runs]}},
                                            projection={"_id": 0, "run_id": 1, "content_item_id": 1, "topic_id": 1}):
        total += 1
        same += assigned.get(row["run_id"], {}).get(row["content_item_id"]) == row["topic_id"]
    return round(same / total, 4) if total else 0.0


def summarize(report: dict) -> dict:
    """Keep the label metrics a 3.5 comparison needs from a `score_series` report.

    Args:
        report: `score_series` output (trends not measured).

    Returns:
        Partition ARI/NMI, expectations met and coverage, purity, fragments per label.
    """

    labels = {label: {key: entry.get(key) for key in ("coverage", "purity", "fragments")}
              for label, entry in report["trends_by_label"].items()}
    return {"partition": report["partition"], "expectations_met": report["expectations_met"], "labels": labels}


def main(argv: list[str] | None = None) -> int:
    """Replay each setting over the series and write the comparison report.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--series", required=True, help="backtest series name (also its topic and trend namespace)")
    parser.add_argument("--labels", required=True, type=Path, help="trend label set directory")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--trend-min-items", default="10,20,30", help="comma-separated trend rule thresholds to try")
    parser.add_argument("--shares", default="0.2", help="comma-separated guard shares to try without the trend rule (option A)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    settings = Settings.from_env()
    labels = parse_labels(read_jsonl(args.labels / "labels.jsonl"))
    expectations = load_expectations(args.labels / "expectations.json")
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        series = db["backtest_series"].find_one({"name": args.series}, projection={"run_ids": 1})
        if series is None:
            logger.error("no backtest series named %s", args.series)
            return 1
        runs = load_clusters(db, series["run_ids"])
        params = db["pipeline_runs"].find_one({"_id": runs[0].run_id}, projection={"parameters": 1})["parameters"]
        trending = trending_before(db, args.series, runs)
        present = present_items(db, [run.run_id for run in runs])
        base = GuardSetting("baseline", params["topic_match_min_overlap"], params.get("topic_join_min_overlap") or None,
                            params.get("topic_join_min_cos"), int(params.get("topic_guard_min_items") or 0),
                            float(params.get("topic_guard_min_share") or 0.3))
        settings_list = [base]
        settings_list += [replace(base, name=f"A:share={share}", guard_min_share=float(share))
                          for share in args.shares.split(",") if share]
        settings_list += [replace(base, name=f"C:trend_min_items={value}", trend_min_items=int(value))
                          for value in args.trend_min_items.split(",") if value]
        results = []
        for setting in settings_list:
            assigned = replay(runs, setting, trending)
            run_results = [RunResult(run.run_id, run.evaluated_at, present.get(run.run_id, frozenset()), assigned[run.run_id])
                           for run in runs]
            entry = {"setting": asdict(setting), **summarize(score_series(labels, run_results, None, expectations)),
                     **orphaned_trends(runs, trending, assigned)}
            if setting is base:
                entry["agreement_with_stored"] = baseline_agreement(db, runs, assigned)
            logger.info("setting replayed", extra={"setting": setting.name})
            print(json.dumps({"setting": setting.name, "ari": entry["partition"]["ari"], "met": entry["expectations_met"],
                              "orphan_runs": entry["orphan_runs"], "trend_runs": entry["trend_runs"],
                              "agreement": entry.get("agreement_with_stored")}, ensure_ascii=False))
            results.append(entry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"series": args.series, "runs": len(runs), "results": results}, ensure_ascii=False, indent=2,
                                      default=str) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
