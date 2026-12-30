"""Cold-start verification of clustering validity (DBCV, Silhouette) and timing/RAM on prod windows."""

from __future__ import annotations

import json
import os
import resource
import sys
import time
from typing import Any

import numpy as np
from pymongo import MongoClient

from trend_processor.processing.centering import center, unit_rows
from trend_processor.processing.clustering import (
    cluster,
    cluster_validity,
    describe,
    merge,
    reduce,
    renumber_by_size,
)
from trend_processor.worker.schemas import ProcessingParameters


def rss_mib() -> float:
    """Return process peak RSS in MiB (ru_maxrss is in KiB on Linux)."""
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)


def current_rss_mib() -> float:
    """Return current process RSS in MiB from /proc/self/status."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 2)
    except OSError:
        pass
    return 0.0


def load_window_embeddings(db: Any, run_id: str) -> tuple[list[str], np.ndarray, float]:
    """Load L2-normalized float32 embeddings for kept documents of a run, sorted by document_id."""
    t0 = time.perf_counter()
    doc_ids = sorted(
        d["document_id"]
        for d in db["run_documents"].find(
            {"run_id": run_id, "excluded_reason": None},
            {"document_id": 1, "_id": 0},
        )
    )
    vecs_by_id: dict[str, np.ndarray] = {}
    batch_size = 5000
    for i in range(0, len(doc_ids), batch_size):
        batch = doc_ids[i : i + batch_size]
        cursor = db["document_embeddings"].find(
            {"document_id": {"$in": batch}},
            {"document_id": 1, "vector": 1, "identity": 1, "_id": 0},
        )
        for rec in cursor:
            ident = rec.get("identity") or {}
            # Prefer e5-large if multiple profiles exist; otherwise keep available vector
            did = rec["document_id"]
            if did in vecs_by_id and ident.get("profile") != "e5-large":
                continue
            raw = rec["vector"]
            if isinstance(raw, (bytes, bytearray)):
                arr = np.frombuffer(raw, dtype=np.float32).copy()
            else:
                arr = np.asarray(raw, dtype=np.float32)
            vecs_by_id[did] = arr

    ordered_ids = [d for d in doc_ids if d in vecs_by_id]
    matrix = np.vstack([vecs_by_id[d] for d in ordered_ids]).astype(np.float32, copy=False)
    elapsed = time.perf_counter() - t0
    return ordered_ids, matrix, elapsed


def run_one(db: Any, run_id: str, label: str) -> dict[str, Any]:
    """Run cold-start clustering + validity (5k and 10k sample) and collect timings and RAM."""
    run_doc = db["pipeline_runs"].find_one({"_id": run_id})
    step_map = {s["name"]: s for s in run_doc.get("steps", [])}
    stored_counts = step_map["CLUSTER_DOCUMENTS"]["attempts"][-1]["counts"]

    rss_before = current_rss_mib()
    doc_ids, embeddings, load_s = load_window_embeddings(db, run_id)
    params = ProcessingParameters(
        min_cluster_size=100,
        min_samples=5,
        umap_neighbors=10,
        umap_components=5,
        seed=42,
        cluster_selection_method="eom",
        reduction="umap",
        burst_mode="off",
    )

    phases: dict[str, float] = {}
    t_total = time.perf_counter()

    t0 = time.perf_counter()
    original = unit_rows(embeddings)
    centered, _ = center(original)
    phases["center_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    reduced = reduce(centered, params)
    phases["umap_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    raw = cluster(reduced, params)
    phases["hdbscan_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    labels = renumber_by_size(merge(raw, original, params, reduced, None))
    phases["merge_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    clusters = describe(original, labels, params.seed)
    phases["describe_s"] = round(time.perf_counter() - t0, 3)

    t0 = time.perf_counter()
    val_5k = cluster_validity(reduced, original, labels, params.seed, max_points=5000)
    phases["validity_5k_s"] = round(time.perf_counter() - t0, 3)

    total_cluster_s = round(time.perf_counter() - t_total, 3)

    t0 = time.perf_counter()
    val_10k = cluster_validity(reduced, original, labels, params.seed, max_points=10000)
    phases["validity_10k_s"] = round(time.perf_counter() - t0, 3)

    rss_after = current_rss_mib()
    peak_rss = rss_mib()

    outliers = sum(1 for x in labels if x < 0)
    return {
        "window_label": label,
        "run_id": run_id,
        "evaluated_at": run_doc["evaluated_at"].isoformat() if run_doc.get("evaluated_at") else None,
        "documents": len(doc_ids),
        "load_embeddings_s": round(load_s, 3),
        "total_cluster_step_s": total_cluster_s,
        "throughput_docs_per_s": round(len(doc_ids) / total_cluster_s, 1) if total_cluster_s > 0 else 0.0,
        "phases": phases,
        "rss_before_mib": rss_before,
        "rss_after_mib": rss_after,
        "peak_rss_mib": peak_rss,
        "clusters": len(clusters),
        "outliers": outliers,
        "outlier_ratio": round(outliers / len(doc_ids), 4),
        "stored_counts": {
            "clusters": stored_counts.get("clusters"),
            "outliers": stored_counts.get("outliers"),
            "dbcv": stored_counts.get("dbcv_milli", 0) / 1000.0,
            "silhouette_reduced": stored_counts.get("silhouette_reduced_milli", 0) / 1000.0,
            "silhouette_embedding": stored_counts.get("silhouette_milli", 0) / 1000.0,
        },
        "recomputed_5k": {
            "validity_points": val_5k.get("validity_points"),
            "dbcv": val_5k.get("dbcv_milli", 0) / 1000.0,
            "silhouette_reduced": val_5k.get("silhouette_reduced_milli", 0) / 1000.0,
            "silhouette_embedding": val_5k.get("silhouette_milli", 0) / 1000.0,
        },
        "recomputed_10k": {
            "validity_points": val_10k.get("validity_points"),
            "dbcv": val_10k.get("dbcv_milli", 0) / 1000.0,
            "silhouette_reduced": val_10k.get("silhouette_reduced_milli", 0) / 1000.0,
            "silhouette_embedding": val_10k.get("silhouette_milli", 0) / 1000.0,
        },
    }


def main() -> None:
    c = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], serverSelectionTimeoutMS=5000)
    db = c[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    targets = [
        ("min_run_01", "01a2bd27-e3fc-7e50-8412-960139995cd9"),
        ("median_run_15", "01a2bd45-7e2a-7f03-947c-85b748419d91"),
        ("peak_run_28", "01a2bd69-4a3c-7632-95c5-0f01f7ad93d9"),
    ]
    results = []
    for label, rid in targets:
        print(f"[start] {label} ({rid})", file=sys.stderr, flush=True)
        res = run_one(db, rid, label)
        print(
            f"[done] {label}: docs={res['documents']} total={res['total_cluster_step_s']}s "
            f"dbcv(5k/10k)={res['recomputed_5k']['dbcv']}/{res['recomputed_10k']['dbcv']} "
            f"sil_red(5k/10k)={res['recomputed_5k']['silhouette_reduced']}/{res['recomputed_10k']['silhouette_reduced']} "
            f"peak_rss={res['peak_rss_mib']} MiB",
            file=sys.stderr,
            flush=True,
        )
        results.append(res)
    print(json.dumps({"windows": results}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
