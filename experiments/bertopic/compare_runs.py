"""Compare BERTopic experiment runs produced by bertopic.ipynb.

Each run directory holds one or more ``export-*`` folders with ``run.json`` and ``documents.jsonl``.
When documents carry a reference label (``raw_record.demo_group`` for the synthetic demo), the
script reports external clustering scores against it; otherwise it reports structure only.

Usage:
    uv run python compare_runs.py output/<baseline-run> output/<candidate-run> [--out output/comparisons/x]
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from sklearn.metrics import (
    adjusted_rand_score,
    completeness_score,
    homogeneity_score,
    normalized_mutual_info_score,
)

logger = logging.getLogger("compare_runs")


@dataclass
class RunResult:
    """Topic assignments and metadata loaded from one exported run.

    Attributes:
        name: Short display name (encoder model without organisation prefix).
        run_dir: Run directory the export was read from.
        manifest: Parsed ``run.json``.
        record_ids: Document identities in embedding order.
        topics: Topic per document; -1 marks HDBSCAN outliers.
        labels: Reference label per document, or None when the input is unlabeled.
        documents: Document text per record, used for qualitative output.
    """

    name: str
    run_dir: Path
    manifest: dict
    record_ids: list[str]
    topics: list[int]
    labels: list[str] | None
    documents: list[str] = field(default_factory=list)


def latest_export(run_dir: Path) -> Path:
    """Return the newest ``export-*`` directory inside a run.

    Args:
        run_dir: Run directory created by the notebook.

    Returns:
        Path to the lexicographically latest export folder (names embed UTC timestamps).

    Raises:
        FileNotFoundError: If the run has no export.
    """
    exports = sorted(path for path in run_dir.glob("export-*") if path.is_dir())
    if not exports:
        raise FileNotFoundError(f"No export-* directory in {run_dir}")
    return exports[-1]


def load_run(run_dir: Path) -> RunResult:
    """Load the latest export of a run.

    Args:
        run_dir: Run directory created by the notebook.

    Returns:
        Parsed run with assignments and optional reference labels.

    Raises:
        FileNotFoundError: If export files are missing.
        ValueError: If documents.jsonl is empty or labels are only partially present.
    """
    export_dir = latest_export(run_dir)
    manifest = json.loads((export_dir / "run.json").read_text(encoding="utf-8"))
    record_ids, topics, labels, documents = [], [], [], []
    with (export_dir / "documents.jsonl").open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{export_dir}/documents.jsonl:{line_number}: invalid JSON: {error.msg}") from error
            record_ids.append(row["record_id"])
            topics.append(int(row["topic"]))
            labels.append((row.get("raw_record") or {}).get("demo_group"))
            documents.append(row.get("document", ""))
    if not record_ids:
        raise ValueError(f"{export_dir}/documents.jsonl contains no documents")
    present = [label is not None for label in labels]
    if any(present) and not all(present):
        raise ValueError(f"{export_dir}: reference labels present on only some documents")
    name = manifest["encoder"]["model_id"].split("/")[-1]
    return RunResult(name, run_dir, manifest, record_ids, topics, labels if all(present) else None, documents)


def structure_metrics(run: RunResult) -> dict:
    """Summarise cluster structure without reference labels.

    Args:
        run: Loaded run.

    Returns:
        Topic count, outlier count/fraction, and topic sizes sorted descending.
    """
    sizes = Counter(topic for topic in run.topics if topic != -1)
    outliers = sum(topic == -1 for topic in run.topics)
    return {
        "documents": len(run.topics),
        "topics": len(sizes),
        "outliers": outliers,
        "outlier_fraction": round(outliers / len(run.topics), 4),
        "topic_sizes": sorted(sizes.values(), reverse=True),
    }


def label_metrics(run: RunResult) -> dict | None:
    """Score topic assignments against reference labels.

    Outliers are kept as their own predicted cluster (-1), so leaving documents unassigned is penalised.

    Args:
        run: Loaded run.

    Returns:
        ARI, NMI, homogeneity, completeness and per-label topic breakdown; None for unlabeled runs.
    """
    if run.labels is None:
        return None
    breakdown: dict[str, dict[str, int]] = {}
    for label, topic in zip(run.labels, run.topics, strict=True):
        breakdown.setdefault(label, Counter())[str(topic)] += 1
    return {
        "ari": round(adjusted_rand_score(run.labels, run.topics), 4),
        "nmi": round(normalized_mutual_info_score(run.labels, run.topics), 4),
        "homogeneity": round(homogeneity_score(run.labels, run.topics), 4),
        "completeness": round(completeness_score(run.labels, run.topics), 4),
        "label_to_topics": {label: dict(counts) for label, counts in sorted(breakdown.items())},
    }


def agreement(first: RunResult, second: RunResult) -> float:
    """Compute ARI between two runs over the same documents.

    Args:
        first: Baseline run.
        second: Candidate run.

    Returns:
        Adjusted Rand index of the two assignments.

    Raises:
        ValueError: If the runs did not cluster the same documents in the same order.
    """
    if first.record_ids != second.record_ids:
        raise ValueError("Runs used different documents or ordering; agreement is undefined.")
    return round(adjusted_rand_score(first.topics, second.topics), 4)


def run_summary(run: RunResult) -> dict:
    """Collect metrics and relevant settings for one run.

    Args:
        run: Loaded run.

    Returns:
        JSON-serialisable summary.
    """
    encoder = run.manifest["encoder"]
    return {
        "name": run.name,
        "run_dir": str(run.run_dir),
        "model_id": encoder["model_id"],
        "prompt": encoder.get("prompt"),
        "max_sequence_length": encoder.get("max_sequence_length"),
        "embedding_seconds_including_model_load": run.manifest.get("embedding_seconds_including_model_load"),
        "embedding_cache_hit": run.manifest.get("embedding_cache_hit"),
        "fit_seconds": run.manifest.get("fit_seconds"),
        "hdbscan": run.manifest.get("hdbscan"),
        "structure": structure_metrics(run),
        "labels": label_metrics(run),
    }


def render_markdown(report: dict) -> str:
    """Render a comparison report as Markdown.

    Args:
        report: Output of :func:`compare`.

    Returns:
        Markdown text.
    """
    runs = report["runs"]
    lines = ["# BERTopic run comparison", "", "| Metric | " + " | ".join(r["name"] for r in runs) + " |",
             "|---|" + "---|" * len(runs)]

    def row(title: str, values: list) -> None:
        lines.append(f"| {title} | " + " | ".join(str(v) for v in values) + " |")

    row("Topics", [r["structure"]["topics"] for r in runs])
    row("Outlier fraction", [r["structure"]["outlier_fraction"] for r in runs])
    row("Topic sizes", [r["structure"]["topic_sizes"] for r in runs])
    if all(r["labels"] for r in runs):
        for key in ("ari", "nmi", "homogeneity", "completeness"):
            row(key.upper() if len(key) == 3 else key.capitalize(), [r["labels"][key] for r in runs])
    row("Max tokens", [r["max_sequence_length"] for r in runs])
    row("Embedding s (incl. load)", [round(r["embedding_seconds_including_model_load"] or 0, 1) for r in runs])
    row("Cache hit", [r["embedding_cache_hit"] for r in runs])
    lines += ["", f"ARI between runs: {report['agreement_ari']}", ""]
    for r in runs:
        if r["labels"]:
            lines += [f"## {r['name']}: reference label -> topic counts", ""]
            lines += [f"- {label}: {counts}" for label, counts in r["labels"]["label_to_topics"].items()]
            lines.append("")
    return "\n".join(lines)


def compare(baseline_dir: Path, candidate_dir: Path) -> dict:
    """Load two runs and build the comparison report.

    Args:
        baseline_dir: Baseline run directory.
        candidate_dir: Candidate run directory.

    Returns:
        Report with per-run summaries and cross-run agreement.
    """
    baseline, candidate = load_run(baseline_dir), load_run(candidate_dir)
    return {"runs": [run_summary(baseline), run_summary(candidate)], "agreement_ari": agreement(baseline, candidate)}


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: print the Markdown report and optionally save JSON/Markdown.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv[1:]``.

    Returns:
        Process exit code.
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--out", type=Path, help="Directory for comparison.json and comparison.md")
    args = parser.parse_args(argv)
    report = compare(args.baseline, args.candidate)
    markdown = render_markdown(report)
    print(markdown)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=False)
        (args.out / "comparison.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (args.out / "comparison.md").write_text(markdown + "\n", encoding="utf-8")
        logger.info("comparison saved out_dir=%s", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
