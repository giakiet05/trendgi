"""Benchmark harness comparing local baseline vs Spark distributed valley_carve clustering (plan v0.9.1 3.1)."""

from __future__ import annotations

import json
import resource
import time
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from pyspark.sql import SparkSession
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.graph_clustering import ValleyCarveConfig
from trend_processor.processing.spark_clustering.pipeline import (
    SparkClusteringTimings,
    spark_cluster_documents,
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


def generate_synthetic_corpus(
    n_docs: int,
    *,
    emb_dim: int = 128,
    n_topics: int = 12,
    seed: int = 42,
) -> tuple[list[str], np.ndarray, list[str]]:
    """Generate a reproducible synthetic multi-topic corpus for clustering resource benchmarks.

    Args:
        n_docs: Number of documents to synthesize.
        emb_dim: Embedding dimensionality.
        n_topics: Number of latent topic centers.
        seed: Random seed.

    Returns:
        `(texts, embeddings, keyword_tokens)` aligned by document index.
    """

    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(n_topics, emb_dim)).astype(np.float32)
    centers /= np.linalg.norm(centers, axis=1, keepdims=True)

    embeddings = np.empty((n_docs, emb_dim), dtype=np.float32)
    texts: list[str] = []
    tokens: list[str] = []
    for idx in range(n_docs):
        topic = idx % n_topics
        vec = centers[topic] + rng.normal(scale=0.12, size=emb_dim).astype(np.float32)
        vec /= float(np.linalg.norm(vec))
        embeddings[idx] = vec
        t_word = f"topic_{topic}"
        sub_word = f"event_{topic}_{idx % 3}"
        text = f"Breaking {t_word} update {sub_word} report {idx % 17}"
        texts.append(text)
        tokens.append(f"{t_word} {sub_word} update report")
    return texts, embeddings, tokens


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
