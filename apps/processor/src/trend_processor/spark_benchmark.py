"""Benchmark harness comparing local baseline vs Spark distributed valley_carve clustering (plan v0.9.1 3.1)."""

from __future__ import annotations

import json
import math
import resource
import time
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from pyspark import RDD
from pyspark.sql import SparkSession
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.graph_clustering import ValleyCarveConfig
from trend_processor.processing.spark_clustering.features import RawFeatureBlock
from trend_processor.processing.spark_clustering.pipeline import (
    SparkClusteringTimings,
    spark_cluster_documents,
    spark_valley_carve_from_blocks,
)
from trend_processor.worker.schemas import (
    LifecycleParameters,
    ProcessingParameters,
    ScoreParameters,
)


def default_benchmark_params(seed: int = 42) -> ProcessingParameters:
    """Build contract-valid `ProcessingParameters` configured for `valley_carve` benchmarks."""

    return ProcessingParameters.model_validate(
        {
            "max_item_age_hours": 720,
            "cluster_window_hours": 168,
            "trend_window_hours": 6,
            "baseline_windows": 12,
            "min_cluster_size": 100,
            "min_samples": 5,
            "umap_neighbors": 10,
            "umap_components": 5,
            "seed": seed,
            "topic_match_threshold": 0.75,
            "topic_match_mode": "shared_items",
            "clustering_method": "valley_carve",
            "score": ScoreParameters(),
            "lifecycle": LifecycleParameters(
                min_items_enough_data=10,
                min_channels_spread=3,
                change_ratio=1.5,
                stable_observations=3,
                falling_windows_to_end=2,
            ),
        }
    )


@dataclass(frozen=True)
class BenchmarkComparison:
    """Side-by-side timing, cluster summary, and partition agreement between local and Spark runs."""

    n_docs: int
    emb_dim: int
    block_size: int
    local_seconds: float
    spark_seconds: float
    speedup: float
    local_clusters: int
    spark_clusters: int
    local_outliers: int
    spark_outliers: int
    ari: float
    nmi: float
    driver_max_rss_mb: float
    spark_timings: dict[str, float]


def _make_topic_centers(n_topics: int, emb_dim: int, seed: int) -> np.ndarray:
    """Create reproducible unit topic centers `(n_topics, emb_dim)`."""

    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(n_topics, emb_dim)).astype(np.float32)
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)
    return centers


def _build_synthetic_block(
    spec: tuple[int, int, int],
    centers: np.ndarray,
    *,
    emb_dim: int,
    n_topics: int,
    seed: int,
    noise_scale: float,
) -> RawFeatureBlock:
    """Generate one deterministic synthetic `RawFeatureBlock` directly on a Spark executor."""

    block_id, start_idx, end_idx = spec
    bsz = end_idx - start_idx
    rng = np.random.default_rng(seed + 10_000 + block_id)
    topic_ids = np.arange(start_idx, end_idx, dtype=np.int32) % n_topics
    noise = rng.normal(scale=noise_scale, size=(bsz, emb_dim)).astype(np.float32)
    emb = centers[topic_ids] + noise
    norms = np.linalg.norm(emb, axis=1, keepdims=True)
    emb = np.divide(emb, norms, out=np.zeros_like(emb), where=norms > 0).astype(np.float32)
    kw_docs = tuple(
        f"topic_{int(t)} event_{int(t)}_{idx % 3} update report"
        for idx, t in zip(range(start_idx, end_idx), topic_ids, strict=True)
    )
    return RawFeatureBlock(
        block_id=block_id,
        doc_indices=np.arange(start_idx, end_idx, dtype=np.int32),
        embeddings=emb,
        kw_docs=kw_docs,
    )


def generate_distributed_synthetic_blocks(
    spark: SparkSession,
    n_docs: int,
    *,
    emb_dim: int = 1024,
    n_topics: int = 32,
    block_size: int = 1024,
    seed: int = 42,
    noise_scale: float | None = None,
) -> tuple[RDD, int, int]:
    """Generate synthetic `RawFeatureBlock` partitions directly on Spark executors (< 10 KiB tasks).

    Args:
        spark: Active Spark session.
        n_docs: Total number of documents to synthesize.
        emb_dim: Embedding dimensionality.
        n_topics: Number of latent topic centers.
        block_size: Documents per block.
        seed: Random seed.
        noise_scale: Per-dimension Gaussian noise std; defaults to `0.64 / sqrt(emb_dim)` for
            dimension-invariant cluster cohesion (~0.82).

    Returns:
        `(raw_blocks_rdd, n_docs, n_blocks)`.
    """

    eff_noise = (0.64 / math.sqrt(emb_dim)) if noise_scale is None else noise_scale
    centers = _make_topic_centers(n_topics, emb_dim, seed)
    bc_centers = spark.sparkContext.broadcast(centers)
    specs = [
        (block_id, start, min(start + block_size, n_docs))
        for block_id, start in enumerate(range(0, n_docs, block_size))
    ]
    specs_rdd = spark.sparkContext.parallelize(specs, numSlices=len(specs))
    raw_rdd = specs_rdd.map(
        lambda spec: _build_synthetic_block(
            spec,
            bc_centers.value,
            emb_dim=emb_dim,
            n_topics=n_topics,
            seed=seed,
            noise_scale=eff_noise,
        )
    )
    return raw_rdd, n_docs, len(specs)


def generate_synthetic_corpus(
    n_docs: int,
    *,
    emb_dim: int = 128,
    n_topics: int = 12,
    seed: int = 42,
    noise_scale: float | None = None,
) -> tuple[list[str], np.ndarray, list[str]]:
    """Generate a reproducible synthetic multi-topic corpus for clustering resource benchmarks.

    Args:
        n_docs: Number of documents to synthesize.
        emb_dim: Embedding dimensionality.
        n_topics: Number of latent topic centers.
        seed: Random seed.
        noise_scale: Per-dimension Gaussian noise std; defaults to `0.64 / sqrt(emb_dim)`.

    Returns:
        `(texts, embeddings, keyword_tokens)` aligned by document index.
    """

    eff_noise = (0.64 / math.sqrt(emb_dim)) if noise_scale is None else noise_scale
    centers = _make_topic_centers(n_topics, emb_dim, seed)
    rng = np.random.default_rng(seed + 1)
    topic_ids = np.arange(n_docs, dtype=np.int32) % n_topics
    embeddings = centers[topic_ids] + rng.normal(scale=eff_noise, size=(n_docs, emb_dim)).astype(np.float32)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    embeddings = np.divide(embeddings, norms, out=np.zeros_like(embeddings), where=norms > 0).astype(np.float32)
    texts = [f"Breaking topic_{int(t)} update event_{int(t)}_{idx % 3} report {idx % 17}" for idx, t in enumerate(topic_ids)]
    tokens = [f"topic_{int(t)} event_{int(t)}_{idx % 3} update report" for idx, t in enumerate(topic_ids)]
    return texts, embeddings, tokens


def benchmark_spark_executor_generated(
    spark: SparkSession,
    n_docs: int,
    *,
    emb_dim: int = 1024,
    n_topics: int = 32,
    block_size: int = 1024,
    seed: int = 42,
    config: ValleyCarveConfig | None = None,
) -> dict[str, Any]:
    """Benchmark pure Spark `valley_carve` with executor-generated blocks (zero driver matrix RAM).

    Args:
        spark: Active Spark session.
        n_docs: Total synthetic documents.
        emb_dim: Embedding dimensionality.
        n_topics: Latent topic count.
        block_size: Documents per block.
        seed: Random seed.
        config: Optional `ValleyCarveConfig`.

    Returns:
        Dictionary with cluster counts, outlier counts, driver max RSS, and stage timings.
    """

    raw_rdd, total_docs, n_blocks = generate_distributed_synthetic_blocks(
        spark,
        n_docs,
        emb_dim=emb_dim,
        n_topics=n_topics,
        block_size=block_size,
        seed=seed,
    )
    timings_out: list[SparkClusteringTimings] = []
    t0 = time.perf_counter()
    labels, _stages = spark_valley_carve_from_blocks(
        spark,
        raw_rdd,
        n_docs=total_docs,
        n_blocks=n_blocks,
        emb_dim=emb_dim,
        texts=None,
        seed=seed,
        config=config,
        timings_out=timings_out,
    )
    elapsed = time.perf_counter() - t0
    unique_clusters = len([int(c) for c in np.unique(labels) if c >= 0])
    max_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    return {
        "n_docs": total_docs,
        "emb_dim": emb_dim,
        "block_size": block_size,
        "n_blocks": n_blocks,
        "spark_seconds": round(elapsed, 3),
        "spark_clusters": unique_clusters,
        "spark_outliers": int(np.sum(labels < 0)),
        "driver_max_rss_mb": max_rss_mb,
        "spark_timings": asdict(timings_out[0]) if timings_out else {},
    }


def compare_local_vs_spark(
    spark: SparkSession,
    texts: list[str],
    embeddings: np.ndarray,
    tokens: list[str | None] | None = None,
    *,
    seed: int = 42,
    block_size: int = 512,
    config: ValleyCarveConfig | None = None,
) -> BenchmarkComparison:
    """Run local baseline and Spark distributed valley_carve on the same corpus and compare results.

    Args:
        spark: Active Spark session (local or cluster).
        texts: Document texts.
        embeddings: Float32 embeddings `(n, d)`.
        tokens: Optional stored keyword tokens.
        seed: Clustering seed.
        block_size: Feature block size for Spark top-k.
        config: Optional `ValleyCarveConfig`.

    Returns:
        `BenchmarkComparison` with wall-clock timings, cluster counts, and ARI/NMI agreement.
    """

    params = default_benchmark_params(seed=seed)

    t0 = time.perf_counter()
    local_res = cluster_documents(texts, embeddings, params, tokens=tokens)
    local_s = time.perf_counter() - t0

    timings_out: list[SparkClusteringTimings] = []
    t1 = time.perf_counter()
    spark_res = spark_cluster_documents(
        spark,
        texts,
        embeddings,
        params,
        tokens=tokens,
        config=config,
        block_size=block_size,
        timings_out=timings_out,
    )
    spark_s = time.perf_counter() - t1

    local_labels = np.asarray(local_res.labels, dtype=int)
    spark_labels = np.asarray(spark_res.labels, dtype=int)
    ari = float(adjusted_rand_score(local_labels, spark_labels)) if len(local_labels) > 0 else 1.0
    nmi = float(normalized_mutual_info_score(local_labels, spark_labels)) if len(local_labels) > 0 else 1.0
    max_rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)

    return BenchmarkComparison(
        n_docs=len(texts),
        emb_dim=int(embeddings.shape[1]),
        block_size=block_size,
        local_seconds=round(local_s, 3),
        spark_seconds=round(spark_s, 3),
        speedup=round(local_s / spark_s, 3) if spark_s > 0 else 0.0,
        local_clusters=len(local_res.clusters),
        spark_clusters=len(spark_res.clusters),
        local_outliers=int(np.sum(local_labels < 0)),
        spark_outliers=int(np.sum(spark_labels < 0)),
        ari=round(ari, 6),
        nmi=round(nmi, 6),
        driver_max_rss_mb=max_rss_mb,
        spark_timings=asdict(timings_out[0]) if timings_out else {},
    )


def format_comparison_json(comparison: BenchmarkComparison) -> str:
    """Serialize a `BenchmarkComparison` to indented JSON."""

    payload: dict[str, Any] = asdict(comparison)
    return json.dumps(payload, indent=2)
