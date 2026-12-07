"""Phase 4: parallel per-macro CPM carving across Spark executors."""

from __future__ import annotations

import logging
from collections.abc import Iterable

import numpy as np
from pyspark import RDD
from scipy import sparse

from trend_processor.processing.graph_clustering import (
    RunFeatures,
    ValleyCarveConfig,
    carve_macro_group,
)
from trend_processor.processing.spark_clustering.features import (
    DistributedFeatures,
    FeatureBlock,
)

logger = logging.getLogger("trend_processor.processing.spark_clustering.carving")

# Warn when a single macro exceeds this document count because one Spark task holds its subgraph in RAM.
DEFAULT_MAX_MACRO_WARN_DOCS = 25_000


def _route_feature_block_by_macro(
    item: tuple[int, FeatureBlock],
    doc_to_macro: np.ndarray,
    doc_to_local: np.ndarray,
) -> Iterable[tuple[int, tuple[np.ndarray, np.ndarray, sparse.csr_matrix]]]:
    """Split a feature block into `(macro_id, (local_positions, emb_slice, tfidf_slice))` records."""

    _block_id, blk = item
    macros = doc_to_macro[blk.doc_indices]
    unique_macros = np.unique(macros[macros >= 0])
    out: list[tuple[int, tuple[np.ndarray, np.ndarray, sparse.csr_matrix]]] = []
    for mid in unique_macros:
        sel = np.flatnonzero(macros == mid)
        global_idx = blk.doc_indices[sel]
        local_pos = doc_to_local[global_idx]
        out.append((int(mid), (local_pos, blk.emb_centered[sel], blk.tfidf[sel])))
    return out


def _route_edge_partition_by_macro(
    iterator: Iterable[tuple[int, int, float]],
    doc_to_macro: np.ndarray,
    doc_to_local: np.ndarray,
) -> Iterable[tuple[int, tuple[np.ndarray, np.ndarray, np.ndarray]]]:
    """Filter intra-macro edges in one partition and emit packed `(macro_id, (rows, cols, vals))` arrays."""

    buckets: dict[int, tuple[list[int], list[int], list[float]]] = {}
    for u, v, w in iterator:
        mu = int(doc_to_macro[u])
        if mu < 0 or mu != int(doc_to_macro[v]):
            continue
        bucket = buckets.get(mu)
        if bucket is None:
            bucket = ([], [], [])
            buckets[mu] = bucket
        bucket[0].append(int(doc_to_local[u]))
        bucket[1].append(int(doc_to_local[v]))
        bucket[2].append(w)

    for mid, (rows, cols, vals) in buckets.items():
        yield (
            mid,
            (
                np.asarray(rows, dtype=np.int32),
                np.asarray(cols, dtype=np.int32),
                np.asarray(vals, dtype=np.float32),
            ),
        )


def _carve_one_macro_task(
    item: tuple[int, tuple[Iterable[tuple[np.ndarray, np.ndarray, sparse.csr_matrix]], Iterable[tuple[np.ndarray, np.ndarray, np.ndarray]]]],
    *,
    macro_sizes: dict[int, int],
    emb_dim: int,
    vocab_size: int,
    seed: int,
    config: ValleyCarveConfig,
) -> tuple[int, list[tuple[np.ndarray, bool]]]:
    """Reconstruct one macro's subgraph and features on an executor and run `carve_macro_group`."""

    macro_id, (feat_chunks, edge_chunks) = item
    sz = macro_sizes[macro_id]

    emb_sub = np.zeros((sz, emb_dim), dtype=np.float32)
    tfidf_ordered: list[tuple[int, sparse.csr_matrix]] = []
    for local_pos, emb_slice, tfidf_slice in feat_chunks:
        emb_sub[local_pos] = emb_slice
        for row_i, lp in enumerate(local_pos):
            tfidf_ordered.append((int(lp), tfidf_slice.getrow(row_i)))

    if tfidf_ordered:
        tfidf_ordered.sort(key=lambda pair: pair[0])
        tfidf_sub = sparse.vstack([row for _lp, row in tfidf_ordered], format="csr").astype(np.float32)
    else:
        tfidf_sub = sparse.csr_matrix((sz, vocab_size), dtype=np.float32)

    edge_list = list(edge_chunks)
    if edge_list:
        rows = np.concatenate([e[0] for e in edge_list])
        cols = np.concatenate([e[1] for e in edge_list])
        vals = np.concatenate([e[2] for e in edge_list])
        sub_adj = sparse.csr_matrix((vals, (rows, cols)), shape=(sz, sz), dtype=np.float32)
        sub_adj.setdiag(0.0)
        sub_adj.eliminate_zeros()
    else:
        sub_adj = sparse.csr_matrix((sz, sz), dtype=np.float32)

    sub_feats = RunFeatures(emb_centered=emb_sub, tfidf=tfidf_sub)
    carved = carve_macro_group(sub_adj, sub_feats, seed=seed, config=config)
    return macro_id, carved


def carve_macros_distributed(
    edges_rdd: RDD,
    features: DistributedFeatures,
    macro_groups: list[np.ndarray],
    *,
    seed: int = 42,
    config: ValleyCarveConfig | None = None,
    max_macro_warn_docs: int = DEFAULT_MAX_MACRO_WARN_DOCS,
) -> tuple[np.ndarray, dict]:
    """Distribute independent macro communities across Spark executors for parallel CPM carving.

    Args:
        edges_rdd: Persisted RDD of `(u, v, weight)` symmetric graph edges.
        features: Persisted `DistributedFeatures`.
        macro_groups: Consolidated macro member arrays sorted by descending size.
        seed: Random seed passed to `carve_macro_group`.
        config: `ValleyCarveConfig` thresholds; defaults to `ValleyCarveConfig()`.
        max_macro_warn_docs: Warn when a single macro exceeds this size (skew / RAM risk).

    Returns:
        `(labels, stages)` matching `valley_carve_cluster` output semantics (`labels` is int array
        with `-1` for outliers; `stages` contains `coarse_labels` and `carved` arrays).
    """

    cfg = config if config is not None else ValleyCarveConfig()
    n = features.n_docs
    coarse_labels = np.full(n, -1, dtype=int)
    carved_flags = np.zeros(n, dtype=bool)
    labels = np.full(n, -1, dtype=int)
    stages = {"coarse_labels": coarse_labels, "carved": carved_flags}

    if n == 0 or not macro_groups:
        return labels, stages

    doc_to_macro = np.full(n, -1, dtype=np.int32)
    doc_to_local = np.full(n, -1, dtype=np.int32)
    macro_sizes: dict[int, int] = {}
    for macro_id, arr in enumerate(macro_groups):
        coarse_labels[arr] = macro_id
        doc_to_macro[arr] = macro_id
        doc_to_local[arr] = np.arange(len(arr), dtype=np.int32)
        macro_sizes[macro_id] = len(arr)

    largest = max(macro_sizes.values())
    if largest > max_macro_warn_docs:
        logger.warning(
            "large macro detected before parallel carving",
            extra={
                "step": "CLUSTER_DOCUMENTS",
                "largest_macro": largest,
                "max_macro_warn_docs": max_macro_warn_docs,
                "hint": "one Spark task holds this macro subgraph in RAM",
            },
        )

    sc = features.blocks_rdd.context
    emb_dim = features.emb_dim
    vocab_size = features.vocab_size
    bc_macro = sc.broadcast(doc_to_macro)
    bc_local = sc.broadcast(doc_to_local)
    try:
        macro_feats_rdd = features.blocks_rdd.flatMap(
            lambda item: _route_feature_block_by_macro(item, bc_macro.value, bc_local.value)
        )
        macro_edges_rdd = edges_rdd.mapPartitions(
            lambda it: _route_edge_partition_by_macro(it, bc_macro.value, bc_local.value)
        )
        num_parts = max(1, min(len(macro_groups), sc.defaultParallelism * 2))
        carved_by_macro = dict(
            macro_feats_rdd.cogroup(macro_edges_rdd, numPartitions=num_parts)
            .map(
                lambda item: _carve_one_macro_task(
                    item,
                    macro_sizes=macro_sizes,
                    emb_dim=emb_dim,
                    vocab_size=vocab_size,
                    seed=seed,
                    config=cfg,
                )
            )
            .collect()
        )
    finally:
        bc_macro.unpersist(blocking=False)
        bc_local.unpersist(blocking=False)

    next_id = 0
    for macro_id, arr in enumerate(macro_groups):
        for loc_indices, is_carved in carved_by_macro.get(macro_id, []):
            global_grp = arr[loc_indices]
            if is_carved:
                carved_flags[global_grp] = True
            labels[global_grp] = next_id
            next_id += 1

    logger.info(
        "parallel macro carving done",
        extra={
            "step": "CLUSTER_DOCUMENTS",
            "macro_count": len(macro_groups),
            "clusters_after_carve": next_id,
            "carved_docs": int(carved_flags.sum()),
        },
    )
    return labels, stages
