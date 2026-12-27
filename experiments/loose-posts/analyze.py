"""Compare the ways of counting loose posts on exported series and write the results as JSON, without post text.

    python analyze.py prod.jsonl.gz 66k.jsonl.gz --reading overhaul3-prod-reading.json --labels sets/benchmark-66k-v2 --output results
"""

from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from diagnose import (
    jump_causes,
    label_precision,
    open_runs,
    opening_evidence,
    watch_after_kept,
)
from simulate import (
    EXACT,
    UNKNOWN,
    Replay,
    check_knowledge,
    compare_trends,
    count_all,
    count_clusters,
    count_flips,
    estimated_outcomes,
    flip_bounds,
    measure_jumps,
    one_story_share,
    simulate,
    stored_outcomes,
)
from trend_processor.processing.review_rules import KEPT, MERGED, WATCH
from trend_processor.worker.schemas import TrendParameters
from verify import compare_with_stored

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ground-truth"))
from evaluate_trends import read_jsonl  # noqa: E402
from trend_scoring import (  # noqa: E402
    RunResult,
    StoredTrend,
    load_expectations,
    parse_labels,
    score_series,
)

# Runs a trend may open late before the report names it: 24 hours.
LATE_RUNS = 4


def render(result: Mapping) -> str:
    """Return JSON with one key per line and lists of plain values on a single line."""

    text = json.dumps(result, ensure_ascii=False, indent=1)
    return re.sub(r"\[[^\[\]{}]*\]", lambda found: re.sub(r"\s*\n\s*", " ", found.group()), text) + "\n"


def load_series(path: Path) -> tuple[dict, list[dict], dict | None]:
    """Read one export: the series line, the runs and the items when they were exported."""

    with gzip.open(path, "rt", encoding="utf-8") as lines:
        rows = [json.loads(line) for line in lines]
    return rows[0], [row for row in rows if row["type"] == "run"], next((row for row in rows if row["type"] == "items"), None)


def describe_loose(runs: Sequence[Mapping]) -> dict:
    """Count how loose posts are spread over the topics of a series."""

    held = [topic for run in runs for topic in run["topics"].values()]
    return {"topic_runs": len(held), "without_cluster": sum(not topic["cluster"] for topic in held),
            "with_loose": sum(topic["loose"] > 0 for topic in held), "more_loose_than_cluster": sum(topic["loose"] > topic["cluster"] for topic in held),
            "cluster_posts": sum(topic["cluster"] for topic in held), "loose_posts": sum(topic["loose"] for topic in held)}


def judge_estimate(runs: Sequence[Mapping], min_probability: float) -> dict:
    """Test the estimate of a check on the checks without loose posts, whose answer is known."""

    table: Counter[tuple[str, bool]] = Counter()
    for run, stored in zip(runs, stored_outcomes(runs), strict=True):
        for topic_id, outcome in stored.items():
            if check_knowledge(run, topic_id) == EXACT and outcome in (KEPT, WATCH):
                table[outcome, one_story_share(run, topic_id, min_probability) > 0.5] += 1
    kept, watch = table[KEPT, True] + table[KEPT, False], table[WATCH, True] + table[WATCH, False]
    right = (table[KEPT, True] / kept if kept else None, table[WATCH, False] / watch if watch else None)
    return {"kept": kept, "watch": watch, "kept_right": right[0], "watch_right": right[1],
            "balanced_accuracy": round(sum(right) / 2, 4) if None not in right else None}


def describe_flips(runs: Sequence[Mapping], min_probability: float) -> dict:
    """Count the flips between passed and watched as stored, as estimated, and the range nothing can leave."""

    stored, estimated = stored_outcomes(runs), estimated_outcomes(runs, min_probability)
    sequences: dict[str, list[str | None]] = {}
    kinds: Counter[str] = Counter()
    for run, outcomes, guessed in zip(runs, stored, estimated, strict=True):
        for topic_id, outcome in outcomes.items():
            known = check_knowledge(run, topic_id)
            kinds[f"{known}_{outcome}"] += 1
            if topic_id in guessed:
                free = known == UNKNOWN and outcome in (KEPT, WATCH)
                sequences.setdefault(topic_id, []).append(None if free else outcome)
    bounds = [flip_bounds(sequence) for sequence in sequences.values()]
    return {"checks": dict(sorted(kinds.items())), "stored": sum(count_flips(stored).values()), "estimated": sum(count_flips(estimated).values()),
            "lowest": sum(low for low, _ in bounds), "highest": sum(high for _, high in bounds),
            "stored_per_topic": count_flips(stored), "estimated_per_topic": count_flips(estimated)}


def describe_variant(base: Replay, other: Replay, runs: Sequence[Mapping], names: Mapping[str, str], verdicts: Mapping[str, str]) -> dict:
    """Describe what a variant does to every trend of the current rules."""

    merged = {check["other_topic_id"]: check["topic_id"] for run in runs for check in run["checks"] if check["outcome"] == MERGED}
    rows, extra = compare_trends(base.trends, other.trends, merged, len(runs))
    for row in rows:
        row |= {"name": names.get(row["topic_id"]), "verdict": verdicts.get(row["trend_id"]),
                "posts": [entry.get(row["topic_id"], {}).get("posts_24h", 0) for entry in base.rows],
                "variant_posts": [entry.get(row["topic_id"], {}).get("posts_24h", 0) for entry in other.rows]}
    summary = {}
    for verdict in sorted({row["verdict"] or "all" for row in rows}):
        own = [row for row in rows if (row["verdict"] or "all") == verdict]
        summary[verdict] = {"trends": len(own), "lost": sum(row["lost"] for row in own), "late": sum((row["delay"] or 0) > 0 for row in own),
                            "very_late": sum((row["delay"] or 0) > LATE_RUNS for row in own), "ended_early": sum((row["early"] or 0) > 0 for row in own),
                            "split": sum(row["pieces"] > 1 for row in own)}
    return {"summary": summary, "trends_opened": len(other.trends), "jumps": measure_jumps(base, other), "trends": rows,
            "extra": [{"topic_id": trend.topic_id, "name": names.get(trend.topic_id), "opened": trend.opened, "ended": trend.ended} for trend in extra]}


def score_labels(runs: Sequence[Mapping], items: Mapping, replay: Replay, names: Mapping[str, str], labels_dir: Path, *, loose: bool,
                 kept_only: bool) -> dict:
    """Score a replay of the 66k set with the scorer used for every earlier report.

    Args:
        runs: Exported runs.
        items: Exported topic per item.
        replay: Trends to score.
        names: Topic names.
        labels_dir: Label set.
        loose: Whether loose posts belong to their topic.
        kept_only: Leave out the posts excluded before clustering.

    Returns:
        Scores of the whole set and per labeled story.
    """

    ids, results = items["ids"], []
    moments = [datetime.fromtimestamp(run["evaluated_at"], timezone.utc) for run in runs]
    for run, moment in zip(runs, moments, strict=True):
        rows = [row for row in items["runs"][run["run_id"]] if not (kept_only and row[3])]
        results.append(RunResult(run["run_id"], moment, frozenset(ids[row[0]] for row in rows),
                                 {ids[row[0]]: row[1] for row in rows if row[1] and (loose or not row[2])}))
    trends = [StoredTrend(trend.id, trend.topic_id, moments[trend.opened], runs[trend.opened]["run_id"], names.get(trend.topic_id),
                          status=trend.state.status, ended_at=None if trend.ended is None else moments[trend.ended]) for trend in replay.trends]
    report = score_series(parse_labels(read_jsonl(labels_dir / "labels.jsonl")), results, trends, load_expectations(labels_dir))
    return {"expectations_met": report["expectations_met"], "partition": report["partition"], "false_positives": report["false_positives"],
            "micro_events": report["micro_events"],
            "stories": {name: {"tier": entry["tier"], "met": entry["met"], "checked": entry["checked"], "coverage": entry["coverage"], "purity": entry["purity"],
                               "fragments": entry["fragments"], "detected": entry["detection"]["detected"], "opened_at": entry["detection"]["opened_at"],
                               "delay_hours": entry["detection"]["delay_hours"], "trend_count": entry["lifecycle"].get("trend_count"),
                               "failed": [check["check"] for check in entry["checks"] if check["met"] is False]}
                        for name, entry in report["trends_by_label"].items()}}


def analyze(path: Path, verdicts: Mapping[str, str], labels_dir: Path | None) -> dict:
    """Verify the simulation on one series, then measure the variants.

    Args:
        path: Export of the series.
        verdicts: Reading of each trend by trend ID; empty when there is none.
        labels_dir: Label set, only for a series exported with its items.

    Returns:
        Everything measured. Only the verification when it fails.
    """

    series, runs, items = load_series(path)
    params, names = TrendParameters(**series["parameters"]["trend"]), series["topics"]
    sure = series["parameters"]["review"]["llm_min_probability"]
    stored, estimated = stored_outcomes(runs), estimated_outcomes(runs, sure)
    base = simulate(runs, params, count_all, stored)
    checked = compare_with_stored(base, runs, series["trends"])
    result = {"series": series["name"], "runs": len(runs), "verification": checked}
    if min(checked["same_counts"], checked["same_state"], checked["trends_equal"] / checked["trends_stored"]) < 0.99:
        return result
    replays = {"a4_stored_checks": simulate(runs, params, count_clusters, stored), "a4_estimated_checks": simulate(runs, params, count_clusters, estimated),
               "today_estimated_checks": simulate(runs, params, count_all, estimated)}
    result |= {"loose": describe_loose(runs), "estimate_quality": judge_estimate(runs, sure), "flips": describe_flips(runs, sure),
               "jumps_today": measure_jumps(base, base), "variants": {name: describe_variant(base, replay, runs, names, verdicts) for name, replay in replays.items()}}
    bare = replays["a4_stored_checks"]
    result["after_the_fact"] = {"watch_after_kept": watch_after_kept(runs), "open_runs": open_runs(base, bare, runs), "a4_openings": opening_evidence(bare, runs),
                                 "a4_jumps": jump_causes(base, bare, runs)}
    if items and labels_dir:
        labels = {row.content_item_id: row.label for row in parse_labels(read_jsonl(labels_dir / "labels.jsonl")).values() if not row.unsure}
        result["after_the_fact"]["label_precision"] = label_precision(runs, items, labels, names)
        result["labels"] = {f"{name}{'_kept' if kept else ''}": score_labels(runs, items, replay, names, labels_dir, loose=not name.startswith("a4"), kept_only=kept)
                            for name, replay in {"today": base, **replays}.items() for kept in (False, True)}
    return result


def main() -> None:
    """Analyze every export and write one JSON file per series."""

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("exports", nargs="+", type=Path)
    parser.add_argument("--reading", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    reading = json.loads(args.reading.read_text(encoding="utf-8"))
    by_opening = {(row["topic_id"], row["opened_run"] - 1): row["verdict"] for row in reading["trends"]}
    for path in args.exports:
        series, runs, _items = load_series(path)
        order = {run["run_id"]: index for index, run in enumerate(runs)}
        verdicts = {trend["_id"]: verdict for trend in series["trends"]
                    if (verdict := by_opening.get((trend["topic_id"], order[trend["created_by_run_id"]])))}
        result = analyze(path, verdicts, args.labels)
        (args.output / f"{series['name']}.json").write_text(render(result), encoding="utf-8")
        print(series["name"], "verdicts", len(verdicts), "flips", result.get("flips", {}).get("stored"))


if __name__ == "__main__":
    main()
