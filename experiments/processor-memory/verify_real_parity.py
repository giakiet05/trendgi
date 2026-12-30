"""Compare v0.9.32 vs v0.9.33 on real prod data from MongoDB (read-only): filter, cluster, and regroup parity + peak RAM."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import resource
import time
from pathlib import Path

import numpy as np
from pymongo import MongoClient


def cgroup_peak_mb() -> int | None:
    """Return container cgroup v2 memory.peak in MiB if available."""
    for path in ("/sys/fs/cgroup/memory.peak", "/sys/fs/cgroup/memory/memory.max_usage_in_bytes"):
        p = Path(path)
        if p.exists():
            try:
                return int(p.read_text().strip()) // (1024 * 1024)
            except ValueError:
                pass
    return None


def digest(*arrays: np.ndarray) -> str:
    """Return short SHA-256 digest of contiguous array bytes."""
    return hashlib.sha256(b"".join(np.ascontiguousarray(a).tobytes() for a in arrays)).hexdigest()[:16]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=("filter", "cluster", "regroup"))
    parser.add_argument("--run-id", default="01a2bd69-4a3c-7632-95c5-0f01f7ad93d9")
    args = parser.parse_args()

    from trend_processor.processing.clustering import cluster_documents
    from trend_processor.processing.regroup import cluster_leftovers
    from trend_processor.processing.relevance import query_relevance
    from trend_processor.steps.embed_documents import load_matrix
    from trend_processor.storage.processing import (
        QUERY_EMBEDDINGS,
        EligibleDocument,
        selected_documents,
        vector_key,
    )
    from trend_processor.worker.schemas import ProcessingParameters

    client = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)
    db = client[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    run_doc = db["pipeline_runs"].find_one({"_id": args.run_id})
    raw_params = run_doc.get("parameters") or {}
    params = ProcessingParameters.model_validate(raw_params)

    # Resolve embedding identity key from one stored embedding of this run
    sample_rd = db["run_documents"].find_one({"run_id": args.run_id, "excluded_reason": None})
    sample_emb = db["document_embeddings"].find_one({"document_id": sample_rd["document_id"]})
    key = sample_emb["identity_key"]

    started = time.perf_counter()
    phases: dict[str, float] = {}
    out_digest = ""
    extra: dict[str, object] = {}

    has_with_text = "with_text" in inspect.signature(selected_documents).parameters
    sel_extra = {"with_text": False} if has_with_text else {}

    if args.step == "filter":
        from trend_processor.processing.relevance import gated_queries
        from trend_processor.storage.processing import item_discovery, load_query_embeddings

        docs = selected_documents(db, args.run_id, kept_only=False, **sel_extra)
        discovery = item_discovery(db, [d.content_item_id for d in docs])
        own = [gated_queries(found.seed, found.queries) if (found := discovery.get(d.content_item_id)) else () for d in docs]
        needed = sorted({q for qs in own for q in qs})
        qvecs = load_query_embeddings(db[QUERY_EMBEDDINGS], needed, key)
        matrix = load_matrix(db, docs, key)
        scores = query_relevance(matrix, own, qvecs)
        off_count = int(np.sum(np.isfinite(scores) & (scores < params.query_relevance_min)))
        out_digest = digest(np.round(np.nan_to_num(scores, nan=-9.0), 6))
        extra = {"documents": len(docs), "gated": sum(1 for qs in own if qs), "off_query": off_count}

    elif args.step == "cluster":
        docs = selected_documents(db, args.run_id, kept_only=True, **sel_extra)
        matrix = load_matrix(db, docs, key)
        options: dict[str, object] = {}
        if "restore" in inspect.signature(cluster_documents).parameters:
            from trend_processor.steps.embed_documents import reload_matrix

            options["restore"] = lambda target: reload_matrix(db, docs, key, target)
        found = cluster_documents(
            matrix,
            params,
            on_phase=lambda name, seconds: phases.__setitem__(name, round(seconds, 2)),
            **options,
        )
        out_digest = digest(np.asarray(found.labels), *(c.centroid for c in found.clusters))
        extra = {
            "documents": len(docs),
            "clusters": len(found.clusters),
            "outliers": sum(1 for x in found.labels if x < 0),
            "validity": found.validity,
        }

    elif args.step == "regroup":
        # Leftovers = kept documents without a topic_id in run_documents (or cluster_label == -1)
        all_docs = selected_documents(db, args.run_id, kept_only=True, **sel_extra)
        leftover_ids = set(
            r["document_id"]
            for r in db["run_documents"].find(
                {"run_id": args.run_id, "excluded_reason": None, "topic_id": None},
                {"document_id": 1, "_id": 0},
            )
        )
        leftovers = [d for d in all_docs if d.id in leftover_ids]
        has_restore = "restore" in inspect.signature(cluster_leftovers).parameters
        if has_restore:
            # v0.9.33 path: load ONLY leftover vectors + restore
            from trend_processor.steps.embed_documents import reload_matrix

            matrix = load_matrix(db, leftovers, key)
            found = cluster_leftovers(matrix, params, restore=lambda target: reload_matrix(db, leftovers, key, target))
        else:
            # v0.9.32 path: load full window, then slice leftovers
            full_matrix = load_matrix(db, all_docs, key)
            idx_by_id = {d.id: i for i, d in enumerate(all_docs)}
            matrix = full_matrix[[idx_by_id[d.id] for d in leftovers]]
            found = cluster_leftovers(matrix, params)
        out_digest = digest(np.asarray(found.labels), *(c.centroid for c in found.clusters))
        extra = {
            "all_documents": len(all_docs),
            "leftovers": len(leftovers),
            "regroup_clusters": len(found.clusters),
        }

    client.close()
    print(
        json.dumps(
            {
                "step": args.step,
                "run_id": args.run_id,
                "seconds": round(time.perf_counter() - started, 2),
                "python_peak_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
                "cgroup_peak_mb": cgroup_peak_mb(),
                "digest": out_digest,
                "phases": phases,
                **extra,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
