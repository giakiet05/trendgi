"""Score one pipeline run against a labeled ground-truth set.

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


def main(argv: list[str] | None = None) -> int:
    """Run the evaluation and write the JSON report.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 when the run is missing or evaluates a different time than the labeled set).
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--labels", required=True, type=Path, help="labeled set directory")
    parser.add_argument("--output", type=Path, help="report path; default <labels>/reports/<run-id>.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    manifest = json.loads((args.labels / "manifest.json").read_text(encoding="utf-8"))
    sample, labels = read_jsonl(args.labels / "sample.jsonl"), read_jsonl(args.labels / "labels.jsonl")
    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        run = db["pipeline_runs"].find_one({"_id": args.run_id})
        if run is None or run.get("evaluated_at") is None:
            logger.error("pipeline run %s not found or has no evaluated_at", args.run_id)
            return 1
        evaluated_at = run["evaluated_at"].replace(tzinfo=timezone.utc).isoformat()
        # Labels describe one evaluation window; another T clusters a different population.
        if evaluated_at != manifest["reference_run"]["evaluated_at"]:
            logger.error("run evaluates %s but the labeled set was sampled at %s", evaluated_at, manifest["reference_run"]["evaluated_at"])
            return 1
        ids = [row["content_item_id"] for row in sample]
        cluster_of: dict[str, str] = {}
        for offset in range(0, len(ids), LOOKUP_BATCH):
            query = {"run_id": args.run_id, "content_item_id": {"$in": ids[offset:offset + LOOKUP_BATCH]}}
            for row in db["topic_assignments"].find(query, projection={"content_item_id": 1, "topic_id": 1}):
                cluster_of[row["content_item_id"]] = row["topic_id"]
    documents = join(sample, labels, cluster_of)
    report = {"run_id": args.run_id, "evaluated_at": evaluated_at, "preprocessing_version": run.get("preprocessing_version"),
              "parameters": {key: run["parameters"].get(key) for key in ("cluster_window_hours", "min_cluster_size", "min_samples")},
              "labeled_set": args.labels.name, "run": score_run(documents), "dataset": dataset_profile(documents)}
    output = args.output or args.labels / "reports" / f"{args.run_id}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(format_report(report))
    logger.info("report written: %s", output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
