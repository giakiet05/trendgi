"""Score pipeline runs against a labeled ground-truth set.

Read-only on MongoDB: only `pipeline_runs` and `topic_assignments` are read. A labeled document
counts as clustered when the run assigned it to a topic; everything else (outlier, excluded by a
junk flag, missing) counts as not clustered, so the pipeline is judged as a whole.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import timezone
from pathlib import Path

from pymongo import MongoClient

from sampling import query_group
from scoring import LabeledDocument, dataset_profile, score_run

logger = logging.getLogger("ground_truth.evaluate")
LOOKUP_BATCH = 1000
REPORTED_PARAMETERS = ("cluster_window_hours", "min_cluster_size", "min_samples", "umap_neighbors", "umap_components", "seed",
                       "query_relevance_min", "topic_match_threshold")


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSON Lines file."""

    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def join(sample: list[dict], labels: list[dict], cluster_of: dict[str, str]) -> list[LabeledDocument]:
    """Join the sample, its labels and a run's assignments.

    Args:
        sample: Rows of `sample.jsonl`.
        labels: Rows of `labels.jsonl`.
        cluster_of: Topic ID per content item for the run.

    Returns:
        Labeled documents in sample order.

    Raises:
        KeyError: A sampled document has no label.
    """

    label_of = {row["content_item_id"]: row for row in labels}
    documents = []
    for row in sample:
        label = label_of[row["content_item_id"]]
        documents.append(LabeledDocument(
            content_item_id=row["content_item_id"], label=label["label"], sub_label=label["sub_label"],
            related_label=label["related_label"], unsure=label["unsure"], stratum=row["stratum"], weight=row["weight"],
            query_group=query_group(row["query"]) if row.get("query") else None, source=row["source"],
            cluster=cluster_of.get(row["content_item_id"]),
        ))
    return documents


def format_report(report: dict) -> str:
    """Render the main numbers of a report as plain text.

    Args:
        report: Output of `main` (run facts, `run` and `dataset` sections).

    Returns:
        Multi-line text table.
    """

    run, lines = report["run"], []
    counts = run["documents"]
    lines.append(f"run {report['run_id']}  T={report['evaluated_at']}  labeled={counts['labeled']}  "
                 f"unsure excluded={counts['unsure_excluded']}  clustered={counts['clustered']}")
    lines.append(f"{'topic':<20}{'docs':>5}{'prec':>8}{'recall':>8}{'f1':>8}{'clustered':>11}{'fragments':>11}  best cluster")
    for key, entry in run["topics"].items():
        cells = [f"{entry[name]:.3f}" if entry[name] is not None else "-" for name in ("precision", "recall", "f1", "clustered_share")]
        lines.append(f"{key:<20}{entry['documents']:>5}{cells[0]:>8}{cells[1]:>8}{cells[2]:>8}{cells[3]:>11}"
                     f"{entry['fragments']:>11}  {(entry['best_cluster'] or '-')[:8]}")
    macro = run["macro"]
    lines.append(f"macro: precision={macro['precision']} recall={macro['recall']} f1={macro['f1']} "
                 f"(topics with a cluster: {macro['topics_with_cluster']}/{macro['topics']})")
    lines.append(f"partition on {run['partition']['documents']} target documents: ARI={run['partition']['ari']} NMI={run['partition']['nmi']}")
    for name in ("junk_clustered", "meaningful_unclustered", "target_unclustered"):
        entry = run[name]
        lines.append(f"{name}: {entry['count']}/{entry['documents']} rate={entry['rate']} weighted={entry['weighted_rate']}")
    lines.append(f"junk share of clustered labeled documents: {run['junk_share_of_clustered']}")
    dataset = report["dataset"]
    lines.append(f"off-query among keyword results: {dataset['expanded']['off_query_rate']} "
                 f"(lenient {dataset['expanded']['off_query_rate_lenient']}, n={dataset['expanded']['documents']})")
    lines.append(f"excluded stratum meaningful share: {dataset['excluded_stratum']['meaningful_share']} (n={dataset['excluded_stratum']['documents']}); "
                 f"short-text stratum: {dataset['short_text_stratum']['meaningful_share']} (n={dataset['short_text_stratum']['documents']})")
    return "\n".join(lines)


class RunNotScorable(ValueError):
    """The run is missing or evaluates another time than the labeled set."""


def load_assignments(db, run_id: str, content_item_ids: list[str]) -> dict[str, str]:
    """Read the topic of each sampled content item in one run.

    Args:
        db: MongoDB database holding `topic_assignments`.
        run_id: Pipeline run.
        content_item_ids: Sampled content items.

    Returns:
        Topic ID per assigned content item; unassigned items are absent.
    """

    cluster_of: dict[str, str] = {}
    for offset in range(0, len(content_item_ids), LOOKUP_BATCH):
        query = {"run_id": run_id, "content_item_id": {"$in": content_item_ids[offset:offset + LOOKUP_BATCH]}}
        for row in db["topic_assignments"].find(query, projection={"content_item_id": 1, "topic_id": 1}):
            cluster_of[row["content_item_id"]] = row["topic_id"]
    return cluster_of


def evaluate_run(db, run_id: str, labels_dir: Path, manifest: dict, sample: list[dict], labels: list[dict]) -> dict:
    """Score one run against the labeled set.

    Args:
        db: MongoDB database holding `pipeline_runs` and `topic_assignments`.
        run_id: Pipeline run.
        labels_dir: Labeled set directory (its name is recorded).
        manifest: Parsed `manifest.json`.
        sample: Rows of `sample.jsonl`.
        labels: Rows of `labels.jsonl`.

    Returns:
        Report with run facts, lab metadata (when the run was made by `trend-processor lab`), scores and dataset profile.

    Raises:
        RunNotScorable: The run is missing, has no evaluation time, or evaluates another time.
    """

    run = db["pipeline_runs"].find_one({"_id": run_id})
    if run is None or run.get("evaluated_at") is None:
        raise RunNotScorable(f"pipeline run {run_id} not found or has no evaluated_at")
    evaluated_at = run["evaluated_at"].replace(tzinfo=timezone.utc).isoformat()
    # Labels describe one evaluation window; another T clusters a different population.
    if evaluated_at != manifest["reference_run"]["evaluated_at"]:
        raise RunNotScorable(f"run evaluates {evaluated_at} but the labeled set was sampled at {manifest['reference_run']['evaluated_at']}")
    cluster_of = load_assignments(db, run_id, [row["content_item_id"] for row in sample])
    documents = join(sample, labels, cluster_of)
    lab = run.get("lab")
    return {"run_id": run_id, "evaluated_at": evaluated_at, "preprocessing_version": run.get("preprocessing_version"),
            "parameters": {key: run["parameters"].get(key) for key in REPORTED_PARAMETERS},
            "lab": {"name": lab["name"], "seed": lab.get("seed"), "base_run": lab.get("base_run"), "overrides": lab.get("overrides", {})} if lab else None,
            "labeled_set": labels_dir.name, "run": score_run(documents), "dataset": dataset_profile(documents)}


def main(argv: list[str] | None = None) -> int:
    """Score one or more runs and write their JSON reports.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 when a run is missing or evaluates a different time than the labeled set).
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--database", required=True)
    runs = parser.add_mutually_exclusive_group(required=True)
    runs.add_argument("--run-id", help="one run")
    runs.add_argument("--runs-file", type=Path, help="JSON Lines with a run_id per line, e.g. runs.jsonl of `trend-processor lab run`")
    parser.add_argument("--labels", required=True, type=Path, help="labeled set directory")
    parser.add_argument("--output", type=Path, help="report path for --run-id; default <labels>/reports/<run-id>.json")
    parser.add_argument("--output-dir", type=Path, help="report directory for --runs-file; default <labels>/reports")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    manifest = json.loads((args.labels / "manifest.json").read_text(encoding="utf-8"))
    sample, labels = read_jsonl(args.labels / "sample.jsonl"), read_jsonl(args.labels / "labels.jsonl")
    run_ids = [args.run_id] if args.run_id else [row["run_id"] for row in read_jsonl(args.runs_file)]
    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        for run_id in run_ids:
            try:
                report = evaluate_run(db, run_id, args.labels, manifest, sample, labels)
            except RunNotScorable as error:
                logger.error("%s", error)
                return 1
            if args.run_id and args.output:
                output = args.output
            else:
                output = (args.output_dir or args.labels / "reports") / f"{run_id}.json"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(format_report(report))
            logger.info("report written: %s", output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
