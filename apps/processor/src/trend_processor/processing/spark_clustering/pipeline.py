"""End-to-end Spark-distributed valley_carve clustering pipeline (Milestone 3A)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from pyspark import RDD
from pyspark.sql import SparkSession

from trend_processor.processing.clustering import (
    ClusteringResult,
    cluster_validity,
    describe,
    too_few_documents,
)
from trend_processor.processing.graph_clustering import ValleyCarveConfig
from trend_processor.processing.spark_clustering.carving import carve_macros_distributed
from trend_processor.processing.spark_clustering.features import (
    build_distributed_features,
    distribute_raw_blocks,
)
from trend_processor.processing.spark_clustering.graph import (
    build_distributed_hybrid_snn_graph,
    edges_rdd_to_csr,
)
from trend_processor.processing.spark_clustering.macro import (
    aggregate_group_feature_sums,
    build_macro_groups_milestone_3a,
)
from trend_processor.processing.story_fragments import merge_repeated_story_fragments
from trend_processor.worker.schemas import ProcessingParameters

logger = logging.getLogger("trend_processor.processing.spark_clustering.pipeline")

VALID_CLUSTERING_ENGINES = frozenset({"auto", "spark", "local"})


@dataclass(frozen=True)
class SparkClusteringTimings:
    """Fine-grained wall-clock timings (seconds) for each stage of Spark valley_carve."""

    features_s: float
    graph_s: float
    csr_collect_s: float
    macro_s: float
    carve_s: float
    story_dedup_s: float
    describe_s: float
    validity_s: float
    total_s: float


def should_use_spark_clustering(
    *,
    engine: str,
    spark_master: str,
    n_docs: int,
    min_docs: int,
    clustering_method: str,
) -> bool:
    """Decide whether `CLUSTER_DOCUMENTS` should dispatch to the Spark distributed path.

    Args:
        engine: Configured clustering engine (`"auto"`, `"spark"`, or `"local"`).
        spark_master: Configured Spark master URL (e.g. `"local[*]"` or `"spark://host:7077"`).
        n_docs: Number of kept documents to cluster.
        min_docs: Minimum document count for `"auto"` mode to switch to Spark.
        clustering_method: Selected clustering algorithm (`"valley_carve"` or `"hdbscan"`).

    Returns:
        True when Spark distributed clustering should run.

    Raises:
        ValueError: `engine` is not one of `"auto"`, `"spark"`, `"local"`.
    """

    normalized = engine.strip().lower()
    if normalized not in VALID_CLUSTERING_ENGINES:
        raise ValueError(f"clustering engine must be one of {sorted(VALID_CLUSTERING_ENGINES)}")
    if clustering_method != "valley_carve":
        return False
    if normalized == "local":
        return False
    if normalized == "spark":
        return True
    is_local_master = spark_master.strip().lower().startswith("local")
    return (not is_local_master) and (n_docs >= min_docs)


def spark_valley_carve_from_blocks(
    spark: SparkSession,
    raw_rdd: RDD,
    *,
    n_docs: int,
    n_blocks: int,
    emb_dim: int,
    texts: Sequence[str] | None = None,
    seed: int = 42,
    on_phase: Callable[[str, float], None] | None = None,
    config: ValleyCarveConfig | None = None,
    timings_out: list[SparkClusteringTimings] | None = None,
) -> tuple[np.ndarray, dict]:
    """Run distributed `valley_carve` (features -> top-k/SNN -> macro -> parallel CPM -> dedup) from an executor-loaded RDD.

    Unlike `spark_cluster_documents`, this entry point never requires the driver to hold an `(n, d)`
    NumPy matrix or serialize embeddings inside `sc.parallelize()`, keeping task closures small (< 20 KiB)
    and enabling large-window clustering benchmarks beyond single-node RAM.

    Args:
        spark: Active Spark session.
        raw_rdd: RDD of `RawFeatureBlock` items produced directly on executors.
        n_docs: Total number of documents.
        n_blocks: Total number of feature blocks.
        emb_dim: Embedding vector dimensionality.
        texts: Optional document texts used for `merge_repeated_story_fragments`; skipped if None.
        seed: Random seed for Louvain and CPM sweeps.
        on_phase: Optional `(phase, seconds)` callback.
        config: Optional `ValleyCarveConfig` override.
        timings_out: Optional list appended with `SparkClusteringTimings`.

    Returns:
        `(labels, stages)` where `labels` is an int array (`-1` for outliers).
    """

    vc_cfg = config if config is not None else ValleyCarveConfig()
    report = on_phase or (lambda _phase, _seconds: None)
    t_total = time.perf_counter()

    t0 = time.perf_counter()
    dist_features = build_distributed_features(
        spark,
        raw_rdd,
        n_docs=n_docs,
        n_blocks=n_blocks,
        emb_dim=emb_dim,
        min_df=vc_cfg.min_df,
        max_df=vc_cfg.max_df,
        max_features=vc_cfg.max_features,
    )
    features_s = time.perf_counter() - t0

    edges_rdd = None
    try:
        t1 = time.perf_counter()
        edges_rdd = build_distributed_hybrid_snn_graph(
            dist_features,
            k=vc_cfg.k,
            lexical_weight=vc_cfg.lexical_weight,
            sim_min=vc_cfg.sim_min,
            graph_mode=vc_cfg.graph_mode,
            snn_power=vc_cfg.snn_power,
        )
        graph_s = time.perf_counter() - t1

        t2 = time.perf_counter()
        adj = edges_rdd_to_csr(edges_rdd, n_docs)
        csr_collect_s = time.perf_counter() - t2
        report("graph", features_s + graph_s + csr_collect_s)

        t3 = time.perf_counter()
        macro_groups = build_macro_groups_milestone_3a(
            adj,
            dist_features,
            seed=seed,
            config=vc_cfg,
        )
        macro_s = time.perf_counter() - t3

        t4 = time.perf_counter()
        labels, stages = carve_macros_distributed(
            edges_rdd,
            dist_features,
            macro_groups,
            seed=seed,
            config=vc_cfg,
        )
        carve_s = time.perf_counter() - t4

        t5 = time.perf_counter()
        if texts is not None:
            cluster_ids = sorted(int(label) for label in np.unique(labels) if label >= 0)
            if len(cluster_ids) >= 2:
                id_to_slot = {cid: slot for slot, cid in enumerate(cluster_ids)}
                doc_to_slot = np.full(n_docs, -1, dtype=np.int32)
                for idx, cid in enumerate(labels):
                    if cid >= 0:
                        doc_to_slot[idx] = id_to_slot[int(cid)]
                cluster_sums = aggregate_group_feature_sums(dist_features, doc_to_slot, len(cluster_ids))
                labels = merge_repeated_story_fragments(
                    labels,
                    None,
                    texts,
                    precomputed_cluster_sums=cluster_sums,
                )
        story_dedup_s = time.perf_counter() - t5
        report("valley_carve", macro_s + carve_s + story_dedup_s)
    finally:
        if edges_rdd is not None:
            edges_rdd.unpersist(blocking=False)
        dist_features.unpersist()

    total_s = time.perf_counter() - t_total
    timings = SparkClusteringTimings(
        features_s=round(features_s, 3),
        graph_s=round(graph_s, 3),
        csr_collect_s=round(csr_collect_s, 3),
        macro_s=round(macro_s, 3),
        carve_s=round(carve_s, 3),
        story_dedup_s=round(story_dedup_s, 3),
        describe_s=0.0,
        validity_s=0.0,
        total_s=round(total_s, 3),
    )
    if timings_out is not None:
        timings_out.append(timings)
    return labels, stages


def spark_cluster_documents(
    spark: SparkSession,
    texts: Sequence[str],
    embeddings: np.ndarray,
    params: ProcessingParameters,
    *,
    tokens: Sequence[str | None] | None = None,
    on_phase: Callable[[str, float], None] | None = None,
    config: ValleyCarveConfig | None = None,
    block_size: int | None = None,
    timings_out: list[SparkClusteringTimings] | None = None,
    raw_rdd: RDD | None = None,
    n_blocks: int | None = None,
) -> ClusteringResult:
    """Run distributed `valley_carve` clustering on Spark and return a standard `ClusteringResult`.

    Distributes feature preparation (global mean centering + TF-IDF), symmetric block-pair hybrid
    top-k + SNN graph construction, per-group feature sum aggregation, and parallel per-macro CPM
    carving across Spark executors, while keeping Milestone 3A Louvain/macro consolidation on the
    sparse graph in the driver.

    Args:
        spark: Active Spark session.
        texts: Analysis texts in document order.
        embeddings: Raw or L2-normalized float32 embeddings `(n, d)`.
        params: Run processing parameters (`seed`, `clustering_method`, etc.).
        tokens: Optional stored keyword token strings per document.
        on_phase: Optional callback invoked as `on_phase(phase_name, seconds)` matching `cluster_documents`.
        config: Optional `ValleyCarveConfig` override; defaults to production `ValleyCarveConfig()`.
        block_size: Optional feature block size override; defaults to `config.block_size`.
        timings_out: Optional list appended with a `SparkClusteringTimings` breakdown when provided.
        raw_rdd: Optional pre-built executor-side `RawFeatureBlock` RDD (avoids `sc.parallelize` bloat).
        n_blocks: Block count for `raw_rdd` when provided.

    Returns:
        `ClusteringResult` contract-compatible with `cluster_documents`.

    Raises:
        ValueError: `texts` and `embeddings` differ in length.
    """

    emb = np.asarray(embeddings, dtype=np.float32)
    if len(texts) != emb.shape[0]:
        raise ValueError("texts and embeddings must have the same length")
    if too_few_documents(len(texts), params):
        return ClusteringResult([], [-1] * len(texts), skipped_reason="TOO_FEW_DOCUMENTS")

    vc_cfg = config if config is not None else ValleyCarveConfig()
    eff_block_size = block_size if block_size is not None else vc_cfg.block_size
    report = on_phase or (lambda _phase, _seconds: None)
    t_total = time.perf_counter()

    if raw_rdd is None:
        raw_rdd, n_docs, eff_n_blocks = distribute_raw_blocks(
            spark,
            emb,
            texts,
            tokens,
            block_size=eff_block_size,
        )
    else:
        n_docs = len(texts)
        eff_n_blocks = n_blocks if n_blocks is not None else max(1, (n_docs + eff_block_size - 1) // eff_block_size)

    core_timings: list[SparkClusteringTimings] = []
    labels, stages = spark_valley_carve_from_blocks(
        spark,
        raw_rdd,
        n_docs=n_docs,
        n_blocks=eff_n_blocks,
        emb_dim=int(emb.shape[1]),
        texts=texts,
        seed=params.seed,
        on_phase=report,
        config=vc_cfg,
        timings_out=core_timings,
    )

    t6 = time.perf_counter()
    result = describe(texts, emb, labels, params, tokens)
    describe_s = time.perf_counter() - t6
    report("keywords", describe_s)

    t7 = time.perf_counter()
    validity = cluster_validity(None, emb, result.labels, params.seed)
    validity_s = time.perf_counter() - t7
    report("validity", validity_s)

    total_s = time.perf_counter() - t_total
    ct = core_timings[0]
    timings = SparkClusteringTimings(
        features_s=ct.features_s,
        graph_s=ct.graph_s,
        csr_collect_s=ct.csr_collect_s,
        macro_s=ct.macro_s,
        carve_s=ct.carve_s,
        story_dedup_s=ct.story_dedup_s,
        describe_s=round(describe_s, 3),
        validity_s=round(validity_s, 3),
        total_s=round(total_s, 3),
    )
    if timings_out is not None:
        timings_out.append(timings)

    logger.info(
        "spark valley_carve completed",
        extra={
            "step": "CLUSTER_DOCUMENTS",
            "n_docs": n_docs,
            "clusters": len(result.clusters),
            "timings": timings.__dict__,
        },
    )
    return ClusteringResult(result.clusters, result.labels, result.skipped_reason, validity, stages)
