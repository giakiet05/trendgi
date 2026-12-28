"""Score a backtest series (or a lab series) against the trend label set.

Read-only on MongoDB: reads `backtest_series`, `pipeline_runs`, `run_documents`, `topics` and `trends`, and
`topic_assignments` for series from before the pipeline overhaul, which did not store the topic on `run_documents`. The report also records the runs' processing parameters (and any that changed mid-series) and the
series overrides, so it stays usable as evidence without the database. The population of a run is the labeled documents in its `run_documents`; a present document
without a topic assignment counts as unclustered. See `trend_scoring.py` for every metric.

    python evaluate_trends.py --mongodb-uri "$PROCESSOR_MONGODB_URI" --database trend_detection \
        --labels sets/trend-labels-20261127 --series bt-66k-v07r8
    python evaluate_trends.py --mongodb-uri mongodb://lab-mongo:27017 --database lab \
        --labels sets/trend-labels-20261127 --runs-file runs.jsonl [--trend-namespace <namespace>]

Two series that select posts differently are compared on one population with `--population-file`: `--dump-population`
writes the posts each run of a series selected, the other series is then scored on the union or on the common posts.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import timezone
from pathlib import Path

from pymongo import MongoClient
from trend_scoring import (
    RunResult,
    StoredTrend,
    compare,
    format_table,
    load_expectations,
    load_known_extra_events,
    parameter_summary,
    parse_labels,
    score_series,
    with_population,
)

logger = logging.getLogger("ground_truth.evaluate_trends")


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSON Lines file."""

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def series_run_ids(db, series: str) -> list[str]:
    """Return the run IDs of a stored backtest series.

    Args:
        db: Pipeline database.
        series: Backtest series name.

    Returns:
        Run IDs as stored.

    Raises:
        ValueError: The series does not exist.
    """

    document = db["backtest_series"].find_one({"name": series}, projection={"run_ids": 1})
    if document is None:
        raise ValueError(f"no backtest series named {series}")
    return list(document["run_ids"])


def load_setup(db, run_ids: list[str], series: str | None) -> dict:
    """Read what a series ran with, so its report stands as evidence without the database.

    Args:
        db: Pipeline database.
        run_ids: Runs of the series, in order.
        series: Backtest series name; None for a lab runs file.

    Returns:
        `parameters` (first run's flat parameters and the keys that changed between runs), the series'
        `parameter_overrides` and the `preprocessing_versions` seen across the runs.
    """

    rows = {row["_id"]: row for row in db["pipeline_runs"].find(
        {"_id": {"$in": run_ids}}, projection={"parameters": 1, "preprocessing_version": 1})}
    ordered = [rows[run_id] for run_id in run_ids if run_id in rows]
    overrides = None
    if series:
        document = db["backtest_series"].find_one({"name": series}, projection={"parameter_overrides": 1})
        overrides = (document or {}).get("parameter_overrides")
    versions = sorted({row.get("preprocessing_version") for row in ordered if row.get("preprocessing_version")})
    return {"parameters": parameter_summary([row.get("parameters") or {} for row in ordered]),
            "parameter_overrides": overrides or {}, "preprocessing_versions": versions}


def load_run(db, run_id: str, kept_only: bool = False) -> RunResult:
    """Read what one run selected and assigned.

    Args:
        db: Pipeline database.
        run_id: Pipeline run.
        kept_only: Leave out posts the pipeline excluded before clustering (replies, bots, off-query posts).

    Returns:
        The run's selected content items and topic per assigned item.

    Raises:
        ValueError: The run is missing or has no evaluation time.
    """

    run = db["pipeline_runs"].find_one({"_id": run_id}, projection={"evaluated_at": 1})
    if run is None or run.get("evaluated_at") is None:
        raise ValueError(f"pipeline run {run_id} not found or has no evaluated_at")
    query = {"run_id": run_id, **({"excluded_reason": None} if kept_only else {})}
    rows = list(db["run_documents"].find(query, projection={"content_item_id": 1, "topic_id": 1}))
    present = frozenset(row["content_item_id"] for row in rows)
    if not any("topic_id" in row for row in rows):
        rows = db["topic_assignments"].find({"run_id": run_id}, projection={"content_item_id": 1, "topic_id": 1})
    topic_of = {row["content_item_id"]: row["topic_id"] for row in rows if row.get("topic_id")}
    if not present:
        logger.warning("run %s has no run_documents", run_id)
    return RunResult(run_id, run["evaluated_at"].replace(tzinfo=timezone.utc), present, topic_of)


def load_trends(db, namespace: str) -> list[StoredTrend]:
    """Read every stored trend of a topic namespace, including lifecycle metadata.

    Args:
        db: Pipeline database.
        namespace: Topic namespace (the series name for pipeline backtests).

    Returns:
        Stored trends.
    """

    rows = db["trends"].find(
        {"namespace": namespace},
        projection={"topic_id": 1, "created_at": 1, "started_at": 1, "created_by_run_id": 1, "topic_at_open.name": 1, "title": 1,
                    "status": 1, "wave": 1, "ended_at": 1},
    )
    names = {row["_id"]: row.get("name") for row in db["topics"].find({"namespace": namespace}, projection={"name": 1})}
    trends: list[StoredTrend] = []
    for row in rows:
        ended_at = row.get("ended_at")
        trends.append(StoredTrend(
            str(row["_id"]), row["topic_id"], (row.get("started_at") or row["created_at"]).replace(tzinfo=timezone.utc),
            row.get("created_by_run_id"), (row.get("topic_at_open") or {}).get("name") or row.get("title") or names.get(row["topic_id"]),
            status=row.get("status"), wave=row.get("wave"),
            ended_at=ended_at.replace(tzinfo=timezone.utc) if ended_at else None,
        ))
    return trends


def load_facets(db, namespace: str) -> dict[str, list[str]] | None:
    """Read the content facet names of every topic.

    Args:
        db: Pipeline database.
        namespace: Topic namespace.

    Returns:
        Names per topic, or None when no topic of the namespace has any (the series ran without facets).
    """

    rows = db["topics"].find({"namespace": namespace}, projection={"facets": 1})
    names = {row["_id"]: [facet["name"] for facet in row.get("facets") or ()] for row in rows}
    return names if any(names.values()) else None


def main(argv: list[str] | None = None) -> int:
    """Score one series and write its JSON report.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 when the series or a run is missing).
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--labels", required=True, type=Path, help="trend label set directory (labels.jsonl, expectations.json)")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--series", help="pipeline backtest series name; its trends are read from the same namespace")
    source.add_argument("--runs-file", type=Path, help="JSON Lines with a run_id per line, e.g. runs.jsonl of `trend-processor lab run`")
    parser.add_argument("--trend-namespace", help="namespace of the stored trends; default the series name, none for --runs-file")
    parser.add_argument("--output", type=Path, help="report path; default <labels>/reports/<series or runs-file parent>.json")
    parser.add_argument("--kept-only", action="store_true", help="score only the posts the pipeline did not exclude before clustering")
    parser.add_argument("--dump-population", type=Path, help="write the posts each run selected to this JSON Lines file")
    parser.add_argument("--population-file", type=Path, help="file of --dump-population from the other series")
    parser.add_argument("--population-mode", choices=("union", "intersect"), default="intersect")
    parser.add_argument("--compare", type=Path, help="baseline report to apply the plan's decision rule against (X points, Y false positives)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    labels = parse_labels(read_jsonl(args.labels / "labels.jsonl"))
    expectations = load_expectations(args.labels)
    extra_events = expectations.get("known_extra_events") or load_known_extra_events(args.labels / "known_extra_events.json")
    name = args.series or args.runs_file.parent.name
    namespace = args.trend_namespace or args.series
    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        try:
            run_ids = series_run_ids(db, args.series) if args.series else [row["run_id"] for row in read_jsonl(args.runs_file)]
            runs = []
            for run_id in run_ids:
                runs.append(load_run(db, run_id, args.kept_only))
                logger.info("run %s loaded: %d documents present", run_id, len(runs[-1].present))
        except ValueError as error:
            logger.error("cannot score series %s: %s", name, error)
            return 1
        if args.dump_population:
            args.dump_population.write_text("".join(json.dumps({"evaluated_at": run.evaluated_at.isoformat(), "present": sorted(run.present)}) + "\n"
                                                    for run in runs), encoding="utf-8")
        if args.population_file:
            others = {row["evaluated_at"]: frozenset(row["present"]) for row in read_jsonl(args.population_file)}
            runs = [with_population(run, RunResult("reference", run.evaluated_at, others[run.evaluated_at.isoformat()], {}), args.population_mode)
                    for run in runs]
        trends = load_trends(db, namespace) if namespace else None
        facets = load_facets(db, namespace) if namespace else None
        setup = load_setup(db, run_ids, args.series)
    if setup["parameters"]["changed"]:
        logger.warning("parameters changed between runs of %s: %s", name, sorted(setup["parameters"]["changed"]))
    report = {"name": name, "namespace": namespace, "labeled_set": args.labels.name, **setup,
              **score_series(labels, runs, trends, expectations, extra_events=extra_events, facets=facets)}
    output = args.output or args.labels / "reports" / f"{name}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(format_table(report))
    if args.compare:
        verdict = compare(json.loads(args.compare.read_text(encoding="utf-8")), report)
        report["comparison"] = {"baseline": args.compare.name, **verdict}
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report["comparison"], ensure_ascii=False))
    logger.info("report written: %s", output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
