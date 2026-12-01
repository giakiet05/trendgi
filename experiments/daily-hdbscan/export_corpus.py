"""Export every kept document of a backtest series with its cached vector, for the 66k real-data cost runs.

Read-only on MongoDB. Runs inside the processor image (processor package and database driver), with the URI in
the environment (`docker run --env-file`), never on the command line:

    python export_corpus.py --database trend_detection --series bt-66k-v08-episode --output data/corpus

A document is in the corpus when at least one run of the series kept it (no filter excluded it there). Writes the
layout `twostage.load_window` reads: `embeddings.npy`, `meta.jsonl` (no text-derived fields: the corpus is only
used for cost, never scored), `present.json` and `run.json`. No vector is computed; documents without a cached
vector are left out and counted.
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
from trend_processor.storage.processing import EMBEDDINGS, RUN_DOCUMENTS, load_embeddings, vector_key

logger = logging.getLogger("daily_hdbscan.export")


def export(db, series: str, output: Path, all_selected: bool = False) -> dict:
    """Write the kept documents of every run of a series and their stored vectors.

    Args:
        db: Pipeline database.
        series: Backtest series name.
        output: Export directory.
        all_selected: Also take documents every run excluded (filters), not only kept ones.

    Returns:
        Summary written to `run.json`.

    Raises:
        ValueError: The series is missing, empty, or its last run has no stored clusters.
    """

    document = db["backtest_series"].find_one({"name": series}, projection={"run_ids": 1})
    if not document or not document.get("run_ids"):
        raise ValueError(f"backtest series {series} not found or empty")
    run_ids = document["run_ids"]
    last = db["pipeline_runs"].find_one({"_id": run_ids[-1]}, projection={"evaluated_at": 1, "parameters": 1})
    cluster = db["run_clusters"].find_one({"run_id": run_ids[-1]}, projection={"identity_key": 1})
    if last is None or cluster is None:
        raise ValueError(f"last run of {series} has no stored clusters")
    key = vector_key(cluster["identity_key"], (last.get("parameters") or {}).get("compose_recipe"))
    rows = list(db[RUN_DOCUMENTS].aggregate([
        {"$match": {"run_id": {"$in": run_ids}} if all_selected else {"run_id": {"$in": run_ids}, "excluded_reason": None}},
        {"$group": {"_id": "$document_id", "content_item_id": {"$first": "$content_item_id"}, "source": {"$first": "$source"},
                    "published_at": {"$first": "$published_at"}}},
        {"$sort": {"_id": 1}},
    ], allowDiskUse=True))
    vectors = load_embeddings(db[EMBEDDINGS], [row["_id"] for row in rows], key)
    kept = [row for row in rows if row["_id"] in vectors]
    output.mkdir(parents=True, exist_ok=True)
    np.save(output / "embeddings.npy", np.ascontiguousarray(np.stack([vectors[row["_id"]] for row in kept]), dtype=np.float32))
    with (output / "meta.jsonl").open("w", encoding="utf-8") as handle:
        for row in kept:
            handle.write(json.dumps({"document_id": row["_id"], "content_item_id": row["content_item_id"], "source": row["source"],
                                     "published_at": row["published_at"].strftime("%Y-%m-%dT%H:%M:%SZ"), "stored_label": None,
                                     "learjet": False}) + "\n")
    (output / "present.json").write_text(json.dumps(sorted({row["content_item_id"] for row in kept})) + "\n", encoding="utf-8")
    summary = {"series": series, "runs": len(run_ids), "all_selected": all_selected, "evaluated_at": last["evaluated_at"].strftime("%Y-%m-%dT%H:%M:%SZ"),
               "documents": len(kept), "without_vector": len(rows) - len(kept), "vector_key": key}
    (output / "run.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and export the corpus.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code (1 when the series cannot be read or no URI is set).
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--database", required=True)
    parser.add_argument("--series", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--all-selected", action="store_true", help="include documents every run's filters excluded")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uri = os.environ.get("PROCESSOR_MONGODB_URI")
    if not uri:
        logger.error("PROCESSOR_MONGODB_URI is not set; pass it with docker run --env-file")
        return 1
    with MongoClient(uri, serverSelectionTimeoutMS=10000) as client:
        try:
            summary = export(client[args.database], args.series, args.output, args.all_selected)
        except ValueError as error:
            logger.error("export failed: %s", error)
            return 1
    logger.info("corpus exported: %s", json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
