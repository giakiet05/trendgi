"""Export one pipeline run's clustering input (kept documents and their cached vectors) for the two-stage experiment.

Read-only on MongoDB. Runs inside the processor image, which has the processor package and the database driver:

    python export_window.py --database trend_detection \
        --series bt-66k-v08-episode --output data/window

Writes `embeddings.npy` (float32, row order = `meta.jsonl` order, the order CLUSTER_DOCUMENTS uses) and
`meta.jsonl` (document ID, content item ID, source, published_at, stored cluster label, Learjet text flag).
No vector is computed: a document without a cached vector aborts the export.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import numpy as np
from pymongo import MongoClient
from trend_processor.steps.embed_documents import load_matrix
from trend_processor.storage.processing import selected_documents, vector_key

logger = logging.getLogger("two_stage.export")


def last_run_id(db, series: str) -> str:
    """Return the last run of a backtest series.

    Args:
        db: Pipeline database.
        series: Backtest series name.

    Returns:
        Run ID of the series' last run.

    Raises:
        ValueError: The series does not exist or has no runs.
    """

    document = db["backtest_series"].find_one({"name": series}, projection={"run_ids": 1})
    if not document or not document.get("run_ids"):
        raise ValueError(f"backtest series {series} not found or empty")
    return document["run_ids"][-1]


def export(db, run_id: str, output: Path) -> dict:
    """Write the kept documents of a run and their stored vectors.

    Args:
        db: Pipeline database.
        run_id: Pipeline run whose CLUSTER_DOCUMENTS input is exported.
        output: Directory for `embeddings.npy`, `meta.jsonl` and `run.json`.

    Returns:
        Summary written to `run.json`.

    Raises:
        ValueError: The run has no stored clusters (identity key unknown).
    """

    run = db["pipeline_runs"].find_one({"_id": run_id}, projection={"evaluated_at": 1, "parameters": 1})
    cluster = db["run_clusters"].find_one({"run_id": run_id}, projection={"identity_key": 1})
    if run is None or cluster is None:
        raise ValueError(f"run {run_id} has no stored clusters")
    recipe = (run.get("parameters") or {}).get("compose_recipe")
    documents = selected_documents(db, run_id, kept_only=True, with_text=True)
    matrix = load_matrix(db, documents, vector_key(cluster["identity_key"], recipe))
    stored = {row["document_id"]: row.get("cluster_label")
              for row in db["run_documents"].find({"run_id": run_id, "excluded_reason": None}, projection={"document_id": 1, "cluster_label": 1})}
    output.mkdir(parents=True, exist_ok=True)
    np.save(output / "embeddings.npy", np.ascontiguousarray(matrix, dtype=np.float32))
    with (output / "meta.jsonl").open("w", encoding="utf-8") as handle:
        for document in documents:
            handle.write(json.dumps({
                "document_id": document.id, "content_item_id": document.content_item_id, "source": document.source,
                "published_at": document.published_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "stored_label": stored.get(document.id),
                # Learjet is not in the label set; the plan's case (v0.9 3.5) is found by name in the text.
                "learjet": "learjet" in (document.text or "").lower(),
            }, ensure_ascii=False) + "\n")
    # Excluded documents stay in the scored population (evaluate_trends.py counts them as unclustered).
    present = sorted({row["content_item_id"] for row in db["run_documents"].find({"run_id": run_id}, projection={"content_item_id": 1})})
    (output / "present.json").write_text(json.dumps(present) + "\n", encoding="utf-8")
    summary = {"run_id": run_id, "evaluated_at": run["evaluated_at"].strftime("%Y-%m-%dT%H:%M:%SZ"), "documents": len(documents), "present": len(present),
               "dimension": int(matrix.shape[1]), "identity_key": cluster["identity_key"], "compose_recipe": recipe,
               "learjet_documents": sum("learjet" in (document.text or "").lower() for document in documents)}
    (output / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and export the window.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 when the series or run cannot be read).
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mongodb-uri", default=os.environ.get("PROCESSOR_MONGODB_URI"), help="default $PROCESSOR_MONGODB_URI")
    parser.add_argument("--database", required=True)
    parser.add_argument("--series", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        try:
            summary = export(db, last_run_id(db, args.series), args.output)
        except ValueError as error:
            logger.error("export failed", extra={"series": args.series, "error": str(error)})
            return 1
    logger.info("window exported: %s", json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
