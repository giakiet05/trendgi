"""Distributed block-wise hybrid top-k and Shared Nearest Neighbor (SNN) graph construction."""

from __future__ import annotations

import logging
from collections.abc import Iterable

import numpy as np
from pyspark import RDD, StorageLevel
from scipy import sparse

from trend_processor.processing.spark_clustering.features import (
    DistributedFeatures,
    FeatureBlock,
)

logger = logging.getLogger("trend_processor.processing.spark_clustering.graph")

NeighborList = list[tuple[int, float]]


def _select_row_topk(
    sim_row: np.ndarray,
    col_indices: np.ndarray,
    *,
    kk: int,
    sim_min: float,
) -> NeighborList:
    """Extract up to `kk` neighbors with similarity >= `sim_min`, sorted by `(-score, doc_id)`."""

    eligible = np.flatnonzero(sim_row >= sim_min)
    if eligible.size == 0:
        return []
    vals = sim_row[eligible]
    cols = col_indices[eligible]
    if eligible.size > kk:
        # Partition top kk first, then sort deterministically by (-score, col_id).
        part = np.argpartition(-vals, kk - 1)[:kk]
        vals = vals[part]
        cols = cols[part]
    order = np.lexsort((cols, -vals))
    return [(int(cols[pos]), float(vals[pos])) for pos in order[:kk]]


def _score_block_pair(
    pair: tuple[tuple[int, FeatureBlock], tuple[int, FeatureBlock]],
    *,
    kk: int,
    lexical_weight: float,
    sim_min: float,
) -> Iterable[tuple[int, NeighborList]]:
    """Compute hybrid similarity on one upper-triangular block pair `(i <= j)` and emit local top-k."""

    (id_i, blk_i), (id_j, blk_j) = pair
    emb_w = np.float32(1.0 - lexical_weight)
    lex_w = np.float32(lexical_weight)

    sim = blk_i.emb_centered @ blk_j.emb_centered.T
    if lexical_weight > 0.0:
        sim = sim * emb_w + lex_w * (blk_i.tfidf @ blk_j.tfidf.T).toarray()

    if id_i == id_j:
        np.fill_diagonal(sim, -np.inf)

    out: list[tuple[int, NeighborList]] = []
    for row_pos in range(sim.shape[0]):
        nbrs = _select_row_topk(sim[row_pos], blk_j.doc_indices, kk=kk, sim_min=sim_min)
        if nbrs:
            out.append((int(blk_i.doc_indices[row_pos]), nbrs))

    if id_i < id_j:
        sim_t = sim.T
        for col_pos in range(sim_t.shape[0]):
            nbrs = _select_row_topk(sim_t[col_pos], blk_i.doc_indices, kk=kk, sim_min=sim_min)
            if nbrs:
                out.append((int(blk_j.doc_indices[col_pos]), nbrs))
    return out


def _merge_topk(left: NeighborList, right: NeighborList, *, kk: int) -> NeighborList:
    """Merge two neighbor candidate lists keeping the top `kk` by `(-score, doc_id)`."""

    combined = left + right
    combined.sort(key=lambda item: (-item[1], item[0]))
    return combined[:kk]


def _sorted_intersection_count(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    """Count common elements between two strictly sorted integer tuples."""

    i = 0
    j = 0
    n_l = len(left)
    n_r = len(right)
    cnt = 0
    while i < n_l and j < n_r:
        a = left[i]
        b = right[j]
        if a == b:
            cnt += 1
            i += 1
            j += 1
        elif a < b:
            i += 1
        else:
            j += 1
    return cnt


def _emit_undirected_candidates(item: tuple[int, NeighborList]) -> Iterable[tuple[tuple[int, int], float]]:
    """Emit canonical undirected edge `(min(u,v), max(u,v))` with directed similarity."""

    u, nbrs = item
    out: list[tuple[tuple[int, int], float]] = []
    for v, score in nbrs:
        if u != v:
            key = (u, v) if u < v else (v, u)
            out.append((key, score))
    return out


def _aggregate_undirected_weight(
    item: tuple[tuple[int, int], Iterable[float]],
    *,
    mutual_only: bool,
) -> Iterable[tuple[int, tuple[int, float]]]:
    """Compute symmetric average weight `(w_uv + w_vu) / 2` and filter mutual edges if configured."""

    (u, v), scores_iter = item
    scores = list(scores_iter)
    if mutual_only and len(scores) < 2:
        return []
    avg_sim = float(sum(scores)) * 0.5
    if avg_sim <= 0.0:
        return []
    return [(u, (v, avg_sim))]


def _compute_snn_edges(
    item: tuple[int, tuple[tuple[int, float, tuple[int, ...]], tuple[int, ...]]],
    *,
    kk: int,
    snn_power: float,
) -> Iterable[tuple[int, int, float]]:
    """Weight an undirected edge `(u, v)` by `(shared_neighbors / kk) ** snn_power` and emit both directions."""

    v, ((u, avg_sim, nbrs_u), nbrs_v) = item
    shared = _sorted_intersection_count(nbrs_u, nbrs_v)
    if shared <= 0:
        return []
    ratio = min(float(shared) / float(max(kk, 1)), 1.0)
    weight = float(np.float32(avg_sim) * np.power(np.float32(ratio), np.float32(snn_power)))
    if weight <= 1e-6:
        return []
    return [(u, v, weight), (v, u, weight)]


def build_distributed_hybrid_snn_graph(
    features: DistributedFeatures,
    *,
    k: int = 20,
    lexical_weight: float = 0.35,
    sim_min: float = 0.35,
    graph_mode: str = "snn",
    snn_power: float = 1.0,
) -> RDD:
    """Build a distributed symmetric sparse hybrid kNN/SNN graph as an RDD of `(u, v, weight)` edges.

    Avoids broadcasting or collecting the full `(n, d)` feature matrix by scoring symmetric block pairs
    `(i <= j)` in parallel across Spark executors, reducing global top-k per document, and computing
    SNN overlap counts via distributed neighbor-list joins.

    Args:
        features: Persisted `DistributedFeatures` from `build_distributed_features`.
        k: Number of directed nearest neighbors per document.
        lexical_weight: Weight in `[0, 1]` placed on sparse TF-IDF cosine.
        sim_min: Minimum hybrid similarity required to keep a directed neighbor edge.
        graph_mode: `"symmetric"`, `"mutual"`, `"snn"`, or `"mutual_snn"`.
        snn_power: Exponent on `shared_neighbors / k`.

    Returns:
        Persisted RDD of `(u, v, weight)` directed entries of the symmetric zero-diagonal graph.
    """

    n = features.n_docs
    sc = features.blocks_rdd.context
    if n < 2:
        return sc.parallelize([], numSlices=1).persist(StorageLevel.MEMORY_AND_DISK)

    kk = min(k, n - 1)
    num_parts = max(2, sc.defaultParallelism * 2)
    block_pairs = features.blocks_rdd.cartesian(features.blocks_rdd).filter(
        lambda pair: pair[0][0] <= pair[1][0]
    )
    directed_rdd = (
        block_pairs.flatMap(
            lambda pair: _score_block_pair(
                pair,
                kk=kk,
                lexical_weight=lexical_weight,
                sim_min=sim_min,
            )
        )
        .reduceByKey(lambda a, b: _merge_topk(a, b, kk=kk), numPartitions=num_parts)
        .persist(StorageLevel.MEMORY_AND_DISK)
    )

    try:
        mutual_only = graph_mode in ("mutual", "mutual_snn")
        undirected_rdd = (
            directed_rdd.flatMap(_emit_undirected_candidates)
            .groupByKey(numPartitions=num_parts)
            .flatMap(lambda item: _aggregate_undirected_weight(item, mutual_only=mutual_only))
        )

        if graph_mode in ("symmetric", "mutual"):
            edges_rdd = undirected_rdd.flatMap(
                lambda item: [(item[0], item[1][0], item[1][1]), (item[1][0], item[0], item[1][1])]
            ).persist(StorageLevel.MEMORY_AND_DISK)
        else:
            neighbor_sets = directed_rdd.mapValues(
                lambda nbrs: tuple(sorted(v for v, _score in nbrs))
            )
            edges_rdd = (
                undirected_rdd.join(neighbor_sets, numPartitions=num_parts)
                .map(lambda item: (item[1][0][0], (item[0], item[1][0][1], item[1][1])))
                .join(neighbor_sets, numPartitions=num_parts)
                .flatMap(lambda item: _compute_snn_edges(item, kk=kk, snn_power=snn_power))
                .persist(StorageLevel.MEMORY_AND_DISK)
            )

        edge_count = edges_rdd.count()
    finally:
        directed_rdd.unpersist(blocking=False)

    logger.info(
        "distributed hybrid graph built",
        extra={
            "step": "CLUSTER_DOCUMENTS",
            "n_docs": n,
            "graph_mode": graph_mode,
            "directed_edges": edge_count,
        },
    )
    return edges_rdd


def edges_rdd_to_csr(edges_rdd: RDD, n_docs: int) -> sparse.csr_matrix:
    """Collect a sparse `(u, v, weight)` edge RDD into a float32 CSR matrix `(n_docs, n_docs)`.

    Args:
        edges_rdd: RDD of `(u, v, weight)` tuples.
        n_docs: Number of vertices.

    Returns:
        Symmetric zero-diagonal CSR matrix `(n_docs, n_docs)`.
    """

    if n_docs == 0:
        return sparse.csr_matrix((0, 0), dtype=np.float32)

    def _pack_partition(iterator: Iterable[tuple[int, int, float]]) -> Iterable[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        rows: list[int] = []
        cols: list[int] = []
        vals: list[float] = []
        for u, v, w in iterator:
            rows.append(u)
            cols.append(v)
            vals.append(w)
        if rows:
            yield (
                np.asarray(rows, dtype=np.int32),
                np.asarray(cols, dtype=np.int32),
                np.asarray(vals, dtype=np.float32),
            )

    chunks = edges_rdd.mapPartitions(_pack_partition).collect()
    if not chunks:
        return sparse.csr_matrix((n_docs, n_docs), dtype=np.float32)

    rows_arr = np.concatenate([c[0] for c in chunks])
    cols_arr = np.concatenate([c[1] for c in chunks])
    vals_arr = np.concatenate([c[2] for c in chunks])
    adj = sparse.csr_matrix((vals_arr, (rows_arr, cols_arr)), shape=(n_docs, n_docs), dtype=np.float32)
    adj.setdiag(0.0)
    adj.eliminate_zeros()
    return adj
