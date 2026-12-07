"""Milestone 3A macro consolidation: distributed group feature aggregation plus Louvain/conductance merge."""

from __future__ import annotations

import logging
from collections.abc import Iterable

import numpy as np
from scipy import sparse

from trend_processor.processing.graph_clustering import (
    ValleyCarveConfig,
    conductance_agglomerative_merge,
    louvain_communities,
)
from trend_processor.processing.spark_clustering.features import (
    DistributedFeatures,
    FeatureBlock,
)

logger = logging.getLogger("trend_processor.processing.spark_clustering.macro")


def _block_group_sums(
    item: tuple[int, FeatureBlock],
    doc_to_group: np.ndarray,
) -> Iterable[tuple[int, tuple[np.ndarray, sparse.csr_matrix]]]:
    """Sum centered embeddings and sparse TF-IDF rows per group within one feature block."""

    _block_id, blk = item
    group_ids = doc_to_group[blk.doc_indices]
    unique_groups = np.unique(group_ids[group_ids >= 0])
    out: list[tuple[int, tuple[np.ndarray, sparse.csr_matrix]]] = []
    for gid in unique_groups:
        mask = np.flatnonzero(group_ids == gid)
        emb_sum = blk.emb_centered[mask].sum(axis=0, dtype=np.float64)
        tfidf_sum = sparse.csr_matrix(blk.tfidf[mask].sum(axis=0), dtype=np.float32)
        out.append((int(gid), (emb_sum, tfidf_sum)))
    return out


def _merge_group_sums(
    left: tuple[np.ndarray, sparse.csr_matrix],
    right: tuple[np.ndarray, sparse.csr_matrix],
) -> tuple[np.ndarray, sparse.csr_matrix]:
    """Sum two `(emb_sum, tfidf_sum)` accumulators for the same group."""

    return left[0] + right[0], (left[1] + right[1]).tocsr()


def aggregate_group_feature_sums(
    features: DistributedFeatures,
    doc_to_group: np.ndarray,
    num_groups: int,
) -> tuple[np.ndarray, sparse.csr_matrix]:
    """Aggregate per-group embedding sums and TF-IDF sums across Spark executors.

    Args:
        features: Persisted `DistributedFeatures`.
        doc_to_group: Integer array of length `n_docs` mapping each doc to `0..num_groups-1` or `-1`.
        num_groups: Total number of groups (`m`).

    Returns:
        `(sum_e, sum_t)` where `sum_e` has shape `(num_groups, emb_dim)` (`float64`) and
        `sum_t` is a CSR matrix `(num_groups, vocab_size)` (`float32`).
    """

    if num_groups == 0:
        return (
            np.zeros((0, features.emb_dim), dtype=np.float64),
            sparse.csr_matrix((0, features.vocab_size), dtype=np.float32),
        )

    sc = features.blocks_rdd.context
    bc_map = sc.broadcast(np.asarray(doc_to_group, dtype=np.int32))
    try:
        reduced = dict(
            features.blocks_rdd.flatMap(lambda item: _block_group_sums(item, bc_map.value))
            .reduceByKey(_merge_group_sums)
            .collect()
        )
    finally:
        bc_map.unpersist(blocking=False)

    sum_e = np.zeros((num_groups, features.emb_dim), dtype=np.float64)
    zero_row = sparse.csr_matrix((1, features.vocab_size), dtype=np.float32)
    tfidf_rows: list[sparse.csr_matrix] = []
    for gid in range(num_groups):
        entry = reduced.get(gid)
        if entry is None:
            tfidf_rows.append(zero_row)
        else:
            sum_e[gid] = entry[0]
            tfidf_rows.append(entry[1])
    sum_t = sparse.vstack(tfidf_rows, format="csr").astype(np.float32)
    return sum_e, sum_t


def build_macro_groups_milestone_3a(
    adj: sparse.csr_matrix,
    features: DistributedFeatures,
    *,
    seed: int = 42,
    config: ValleyCarveConfig | None = None,
) -> list[np.ndarray]:
    """Run Coarse Louvain on the sparse graph and consolidate macros using Spark-aggregated sums.

    Milestone 3A keeps the exact sequential semantics of `louvain_communities` and
    `conductance_agglomerative_merge` on the sparse graph while avoiding collecting the full
    `(n, d)` embeddings or `(n, V)` TF-IDF matrix to the driver.

    Args:
        adj: Symmetric non-negative CSR affinity graph `(n, n)`.
        features: Persisted `DistributedFeatures` for distributed group-sum aggregation.
        seed: Random seed for Louvain sweeps.
        config: `ValleyCarveConfig` thresholds; defaults to `ValleyCarveConfig()`.

    Returns:
        Consolidated macro member index arrays sorted by descending size.
    """

    cfg = config if config is not None else ValleyCarveConfig()
    n = adj.shape[0]
    if n == 0:
        return []

    coarse_raw = louvain_communities(adj, resolution=cfg.coarse_res, seed=seed)
    by_coarse: dict[int, list[int]] = {}
    for idx, cid in enumerate(coarse_raw):
        by_coarse.setdefault(int(cid), []).append(idx)

    coarse_groups = [
        np.asarray(idxs, dtype=np.int32)
        for idxs in by_coarse.values()
        if len(idxs) >= cfg.min_sub_size
    ]
    if cfg.coarse_merge_emb < 1.0 and len(coarse_groups) >= 2:
        doc_to_group = np.full(n, -1, dtype=np.int32)
        for gid, grp in enumerate(coarse_groups):
            doc_to_group[grp] = gid
        sum_e, sum_t = aggregate_group_feature_sums(features, doc_to_group, len(coarse_groups))
        coarse_groups = conductance_agglomerative_merge(
            coarse_groups,
            adj,
            None,
            merge_min_cond=cfg.coarse_merge_cond,
            merge_emb_cos=cfg.coarse_merge_emb,
            merge_lex_cos=cfg.coarse_merge_lex,
            precomputed_sums=(sum_e, sum_t),
        )

    ordered = sorted(coarse_groups, key=lambda g: -len(g))
    sizes = [len(g) for g in ordered]
    logger.info(
        "macro consolidation done (milestone 3A)",
        extra={
            "step": "CLUSTER_DOCUMENTS",
            "macro_count": len(ordered),
            "largest_macro": sizes[0] if sizes else 0,
            "p50_macro": int(np.median(sizes)) if sizes else 0,
            "p95_macro": int(np.percentile(sizes, 95)) if sizes else 0,
        },
    )
    return ordered
