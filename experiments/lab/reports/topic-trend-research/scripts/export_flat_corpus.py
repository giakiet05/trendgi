"""Export the exact 59-run flat-volume lab corpus and cached UMAP reductions for read-only experiments.

Reads `flat-mcs100-s42` (and verifies identical document selection on seeds 43 and 44) from `lab-mongo`
without modifying the database, and writes:
    - `docs.jsonl`: unique selected documents with metadata, analysis text, and stored keyword tokens.
    - `embeddings.npy`: L2-normalized float32 embeddings `(N, 1024)` matching `docs.jsonl` order.
    - `runs.json`: 59 evaluation runs with timestamps, all present doc indices, kept doc indices,
      and the base processing parameters.
    - `umap_s{42,43,44}.npz`: cached 5D UMAP arrays from `experiments/lab/runs/umap-cache` per run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
from datetime import timezone
from pathlib import Path

import numpy as np
from pymongo import ASCENDING, MongoClient

from trend_processor.processing.embedding import from_binary
from trend_processor.storage.mongo import DOCUMENTS, OBSERVATIONS
from trend_processor.storage.observations import latest_interactions
from trend_processor.storage.processing import (
    EMBEDDINGS,
    RUN_DOCUMENTS,
    collection_start,
    item_channels,
)

logger = logging.getLogger("topic_trend_research.export_flat_corpus")
IDENTITY_KEY = "597763011bd251f5"
SEEDS = (42, 43, 44)


def umap_cache_key(embeddings: np.ndarray, *, neighbors: int, components: int, seed: int, reduction: str = "umap") -> str:
    """Compute the exact `CachingReducer.key` hex digest for a run's embeddings and UMAP parameters.

    Args:
        embeddings: Float32 embedding matrix `(n, d)` in kept-document order.
        neighbors: UMAP `n_neighbors`.
        components: UMAP `n_components`.
        seed: Random seed.
        reduction: Reduction mode name.

    Returns:
        32-character hex cache key matching `lab.CachingReducer`.
    """

    digest = hashlib.sha256(np.ascontiguousarray(embeddings, dtype=np.float32).tobytes())
    digest.update(json.dumps({
        "shape": list(embeddings.shape),
        "neighbors": neighbors,
        "components": components,
        "seed": seed,
        "reduction": reduction,
    }, sort_keys=True).encode())
    return digest.hexdigest()[:32]


def export_corpus(
    mongo_uri: str,
    database: str,
    umap_cache_dir: Path,
    out_dir: Path,
    *,
    series_prefix: str = "flat-mcs100",
    verify_other_seeds: bool = True,
) -> None:
    """Export a 59-run lab series dataset and cached UMAP reductions to `out_dir`.

    Args:
        mongo_uri: MongoDB URI pointing at `lab-mongo`.
        database: Database name (`lab`).
        umap_cache_dir: Path to `experiments/lab/runs/umap-cache`.
        out_dir: Destination directory for cached dataset files.
        series_prefix: Lab series prefix without `-s42` suffix (e.g. `"flat-mcs100"` or `"mcs100"`).
        verify_other_seeds: Whether to verify seeds 43 and 44 have identical kept document sets.

    Raises:
        RuntimeError: Required runs, embeddings, or UMAP cache entries are missing or inconsistent.
    """

    out_dir.mkdir(parents=True, exist_ok=True)
    with MongoClient(mongo_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[database]
        base_runs = list(db["pipeline_runs"].find(
            {"lab.name": f"{series_prefix}-s42"},
            projection={"_id": 1, "evaluated_at": 1, "parameters": 1},
        ).sort("evaluated_at", ASCENDING))
        if len(base_runs) != 59:
            raise RuntimeError(f"expected 59 runs in {series_prefix}-s42, got {len(base_runs)}")

        cov_start = collection_start(db)
        run_entries: list[dict] = []
        unique_doc_ids: set[str] = set()
        run_present_ids: list[list[str]] = []
        run_kept_ids: list[list[str]] = []

        for run in base_runs:
            run_id = run["_id"]
            rows = list(db[RUN_DOCUMENTS].find(
                {"run_id": run_id},
                projection={"document_id": 1, "content_item_id": 1, "excluded_reason": 1},
            ).sort("document_id", ASCENDING))
            present_ids = [row["document_id"] for row in rows]
            kept_ids = [row["document_id"] for row in rows if row.get("excluded_reason") is None]
            run_present_ids.append(present_ids)
            run_kept_ids.append(kept_ids)
            unique_doc_ids.update(present_ids)
            eval_at = run["evaluated_at"].replace(tzinfo=timezone.utc).isoformat()
            run_entries.append({
                "run_id": run_id,
                "evaluated_at": eval_at,
                "present_count": len(present_ids),
                "kept_count": len(kept_ids),
            })

        # Verify seeds 43 and 44 have identical kept document sets.
        if verify_other_seeds:
            for seed in (43, 44):
                other_runs = list(db["pipeline_runs"].find(
                    {"lab.name": f"{series_prefix}-s{seed}"},
                    projection={"_id": 1, "evaluated_at": 1},
                ).sort("evaluated_at", ASCENDING))
                if len(other_runs) != 59:
                    raise RuntimeError(f"expected 59 runs in {series_prefix}-s{seed}, got {len(other_runs)}")
                for idx, (base_kept, other_run) in enumerate(zip(run_kept_ids, other_runs, strict=True)):
                    other_kept = [
                        row["document_id"]
                        for row in db[RUN_DOCUMENTS].find(
                            {"run_id": other_run["_id"], "excluded_reason": None},
                            projection={"document_id": 1},
                        ).sort("document_id", ASCENDING)
                    ]
                    if other_kept != base_kept:
                        raise RuntimeError(f"run {idx} kept docs differ on seed {seed}")

        sorted_doc_ids = sorted(unique_doc_ids)
        doc_index = {doc_id: i for i, doc_id in enumerate(sorted_doc_ids)}
        logger.info("collected %d unique documents across 59 runs", len(sorted_doc_ids))

        # Load item_documents in batches.
        docs_by_id: dict[str, dict] = {}
        batch = 2000
        for start in range(0, len(sorted_doc_ids), batch):
            chunk = sorted_doc_ids[start:start + batch]
            for row in db[DOCUMENTS].find(
                {"_id": {"$in": chunk}},
                projection={
                    "content_item_id": 1, "source": 1, "published_at": 1, "collected_at": 1,
                    "analysis_text": 1, "keyword_tokens": 1, "text_parts": 1, "channel": 1,
                },
            ):
                docs_by_id[row["_id"]] = row

        item_ids = sorted({docs_by_id[doc_id]["content_item_id"] for doc_id in sorted_doc_ids})
        channels = item_channels(db, item_ids)
        interactions = latest_interactions(db[OBSERVATIONS], item_ids)

        # Load embeddings for IDENTITY_KEY.
        emb_by_doc: dict[str, np.ndarray] = {}
        for start in range(0, len(sorted_doc_ids), batch):
            chunk = sorted_doc_ids[start:start + batch]
            for row in db[EMBEDDINGS].find(
                {"identity_key": IDENTITY_KEY, "document_id": {"$in": chunk}},
                projection={"document_id": 1, "vector": 1},
            ):
                emb_by_doc[row["document_id"]] = from_binary(bytes(row["vector"])).astype(np.float32)

        missing_emb = [doc_id for doc_id in sorted_doc_ids if doc_id not in emb_by_doc]
        if missing_emb:
            raise RuntimeError(f"{len(missing_emb)} documents missing embeddings for {IDENTITY_KEY}")

        embeddings = np.stack([emb_by_doc[doc_id] for doc_id in sorted_doc_ids]).astype(np.float32)
        np.save(out_dir / "embeddings.npy", embeddings)

        with (out_dir / "docs.jsonl").open("w", encoding="utf-8") as handle:
            for doc_id in sorted_doc_ids:
                row = docs_by_id[doc_id]
                item_id = row["content_item_id"]
                ch = channels.get(item_id)
                pub = row["published_at"].replace(tzinfo=timezone.utc).isoformat()
                col = row.get("collected_at")
                col_iso = col.replace(tzinfo=timezone.utc).isoformat() if col else None
                rec = {
                    "document_id": doc_id,
                    "content_item_id": item_id,
                    "source": row["source"],
                    "published_at": pub,
                    "collected_at": col_iso,
                    "channel": ch.channel if ch else row.get("channel"),
                    "is_seed": bool(ch.seed) if ch else False,
                    "interactions": interactions.get(item_id),
                    "analysis_text": row.get("analysis_text") or "",
                    "keyword_tokens": row.get("keyword_tokens"),
                }
                handle.write(json.dumps(rec, ensure_ascii=False) + "\n")

        first_params = base_runs[0]["parameters"]
        umap_neighbors = int(first_params["umap_neighbors"])
        umap_components = int(first_params["umap_components"])

        # Map runs to doc indices and export cached UMAP projections per seed.
        umap_arrays: dict[int, dict[str, np.ndarray]] = {seed: {} for seed in SEEDS}
        cache_hits = {seed: 0 for seed in SEEDS}
        for idx, entry in enumerate(run_entries):
            present_idx = [doc_index[doc_id] for doc_id in run_present_ids[idx]]
            kept_idx = [doc_index[doc_id] for doc_id in run_kept_ids[idx]]
            entry["present_indices"] = present_idx
            entry["kept_indices"] = kept_idx
            kept_emb = embeddings[kept_idx]
            for seed in SEEDS:
                key = umap_cache_key(kept_emb, neighbors=umap_neighbors, components=umap_components, seed=seed)
                path = umap_cache_dir / f"{key}.npy"
                if path.exists():
                    umap_arrays[seed][f"run_{idx:02d}"] = np.load(path).astype(np.float32)
                    cache_hits[seed] += 1

        for seed in SEEDS:
            if cache_hits[seed] == 59:
                np.savez(out_dir / f"umap_s{seed}.npz", **umap_arrays[seed])
            logger.info("seed %d umap cache hits: %d/59", seed, cache_hits[seed])

        meta = {
            "source_series": f"{series_prefix}-s42",
            "identity_key": IDENTITY_KEY,
            "collection_start": cov_start.replace(tzinfo=timezone.utc).isoformat() if cov_start else None,
            "base_parameters": json.loads(json.dumps(first_params, default=str)),
            "runs": run_entries,
        }
        (out_dir / "runs.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        logger.info("exported %d docs and 59 runs to %s", len(sorted_doc_ids), out_dir)


def main() -> int:
    """CLI entrypoint."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mongo-uri", default=os.environ.get("LAB_MONGODB_URI", "mongodb://lab-mongo:27017"))
    parser.add_argument("--database", default="lab")
    parser.add_argument("--series-prefix", default="flat-mcs100")
    parser.add_argument("--umap-cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    export_corpus(args.mongo_uri, args.database, args.umap_cache, args.out, series_prefix=args.series_prefix)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
