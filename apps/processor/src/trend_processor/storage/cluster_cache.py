"""Reuse the clusters another run computed from exactly the same input (`cluster_cache`).

Meant for the lab: two backtest series over the same history cluster the same documents with the same parameters, and
clustering is the slowest step without a model call. Off unless `PROCESSOR_CLUSTER_CACHE` is set.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence

from pymongo.database import Database

from trend_processor.storage.processing import (
    RUN_CLUSTER_MAPS,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    write_run_cluster_map,
    write_run_clusters,
)
from trend_processor.worker.schemas import ProcessingParameters

CLUSTER_CACHE = "cluster_cache"
# Every parameter `cluster_documents` reads; the evaluation time matters only to the burst pass.
CLUSTER_FIELDS = ("min_cluster_size", "min_samples", "umap_neighbors", "umap_components", "seed", "cluster_selection_method", "reduction",
                  "burst_mode", "burst_alpha", "burst_window_hours")
# Fields of `run_clusters` that belong to clustering; the rest was added by later steps of the source run.
ROW_FIELDS = ("label", "size", "centroid", "representative_document_ids", "sample_document_ids", "sources", "identity_key", "embedding_model")


def fingerprint(document_ids: Sequence[str], slot: str, params: ProcessingParameters, evaluated_at: str) -> str:
    """Return the key of one clustering input: documents in order, stored vectors, parameters and evaluation time."""

    values = params.model_dump(mode="json", include=set(CLUSTER_FIELDS))
    text = json.dumps([slot, values, evaluated_at, list(document_ids)], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def remember(db: Database, key: str, run_id: str, counts: Mapping[str, int]) -> None:
    """Point a clustering input to the run that computed it."""

    db[CLUSTER_CACHE].replace_one({"_id": key}, {"run_id": run_id, "counts": dict(counts)}, upsert=True)


def copy_clusters(db: Database, key: str, run_id: str) -> dict[str, int] | None:
    """Give a run the clusters, labels and map of the run that had the same input.

    Args:
        db: Processor database.
        key: Fingerprint of the input.
        run_id: Run that needs clusters.

    Returns:
        Counters of the source run, or None when no run had this input or its details are gone.
    """

    known = db[CLUSTER_CACHE].find_one({"_id": key})
    if not known or known["run_id"] == run_id:
        return None
    rows = [{field: row.get(field) for field in ROW_FIELDS} for row in db[RUN_CLUSTERS].find(
        {"run_id": known["run_id"], "regrouped": {"$ne": True}}).sort("label", 1)]
    labels = {row["document_id"]: row["cluster_label"] for row in db[RUN_DOCUMENTS].find(
        {"run_id": known["run_id"], "cluster_label": {"$ne": None}}, projection={"document_id": 1, "cluster_label": 1})}
    if len(labels) != known["counts"]["documents_clustered"] or len(rows) != known["counts"]["clusters"]:
        return None
    write_run_clusters(db, run_id, rows, labels)
    if drawn := db[RUN_CLUSTER_MAPS].find_one({"run_id": known["run_id"]}):
        write_run_cluster_map(db, {**drawn, "_id": run_id, "run_id": run_id})
    return dict(known["counts"])
