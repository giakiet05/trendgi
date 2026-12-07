"""Unit and Spark-local parity tests for distributed valley_carve clustering (v0.9.1)."""

from __future__ import annotations

import os
import unittest

import numpy as np
from pyspark.sql import SparkSession
from scipy import sparse
from sklearn.metrics import adjusted_rand_score
from trend_processor.config import Settings
from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.graph_clustering import (
    build_hybrid_knn_graph,
    build_run_features,
)
from trend_processor.processing.spark_clustering import (
    SparkClusteringTimings,
    build_distributed_features,
    build_distributed_hybrid_snn_graph,
    distribute_raw_blocks,
    edges_rdd_to_csr,
    should_use_spark_clustering,
    spark_cluster_documents,
)
from trend_processor.spark_benchmark import (
    compare_local_vs_spark,
    default_benchmark_params,
    generate_synthetic_corpus,
)


def _make_clustered_corpus(seed: int = 17) -> tuple[list[str], np.ndarray, list[str]]:
    """Build a corpus with two cohesive topics, one carved sub-event, and copied story fragments."""

    rng = np.random.default_rng(seed)
    dim = 64

    def _unit(vec: np.ndarray) -> np.ndarray:
        return (vec / np.linalg.norm(vec)).astype(np.float32)

    c_main = _unit(rng.normal(size=dim))
    c_sub = _unit(0.45 * c_main + 0.89 * _unit(rng.normal(size=dim)))
    c_other = _unit(rng.normal(size=dim))

    texts: list[str] = []
    tokens: list[str] = []
    vecs: list[np.ndarray] = []

    # 80 posts in main container topic
    for i in range(80):
        vecs.append(_unit(c_main + rng.normal(scale=0.10, size=dim)))
        texts.append(f"Main economic policy summit headline {i}")
        tokens.append("economic policy summit market trade")

    # 25 tight posts in a valley-separated sub-event
    for i in range(25):
        vecs.append(_unit(c_sub + rng.normal(scale=0.04, size=dim)))
        texts.append(f"Emergency bridge collapse rescue bulletin {i}")
        tokens.append("bridge collapse rescue emergency alert")

    # 50 posts in another distinct topic + 20 exact copied story fragments
    for i in range(50):
        vecs.append(_unit(c_other + rng.normal(scale=0.08, size=dim)))
        texts.append(f"National football final stadium victory {i}")
        tokens.append("football final stadium goal victory")
    for _ in range(20):
        vecs.append(_unit(c_other + rng.normal(scale=0.03, size=dim)))
        texts.append("National football final stadium victory viral repost")
        tokens.append("football final stadium goal victory")

    return texts, np.stack(vecs).astype(np.float32), tokens


class EngineSelectionAndConfigTests(unittest.TestCase):
    """Verify clustering engine routing rules and environment variable parsing."""

    def test_should_use_spark_clustering_rules(self) -> None:
        """Auto mode enables Spark only on non-local masters when document count meets min_docs."""

        self.assertFalse(
            should_use_spark_clustering(
                engine="auto",
                spark_master="local[*]",
                n_docs=20_000,
                min_docs=5_000,
                clustering_method="valley_carve",
            )
        )
        self.assertFalse(
            should_use_spark_clustering(
                engine="auto",
                spark_master="spark://100.105.25.6:7077",
                n_docs=1_000,
                min_docs=5_000,
                clustering_method="valley_carve",
            )
        )
        self.assertTrue(
            should_use_spark_clustering(
                engine="auto",
                spark_master="spark://100.105.25.6:7077",
                n_docs=5_000,
                min_docs=5_000,
                clustering_method="valley_carve",
            )
        )
        self.assertTrue(
            should_use_spark_clustering(
                engine="spark",
                spark_master="local[2]",
                n_docs=50,
                min_docs=5_000,
                clustering_method="valley_carve",
            )
        )
        self.assertFalse(
            should_use_spark_clustering(
                engine="spark",
                spark_master="spark://100.105.25.6:7077",
                n_docs=50_000,
                min_docs=0,
                clustering_method="hdbscan",
            )
        )
        self.assertFalse(
            should_use_spark_clustering(
                engine="local",
                spark_master="spark://100.105.25.6:7077",
                n_docs=50_000,
                min_docs=0,
                clustering_method="valley_carve",
            )
        )
        with self.assertRaises(ValueError):
            should_use_spark_clustering(
                engine="invalid",
                spark_master="local[*]",
                n_docs=100,
                min_docs=0,
                clustering_method="valley_carve",
            )

    def test_settings_from_env_parses_clustering_engine_and_min_docs(self) -> None:
        """Settings parses PROCESSOR_CLUSTERING_ENGINE and PROCESSOR_SPARK_CLUSTERING_MIN_DOCS."""

        base_env = {
            "PROCESSOR_MONGODB_URI": "mongodb://localhost:27017/test",
            "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
            "PROCESSOR_CLUSTERING_ENGINE": "spark",
            "PROCESSOR_SPARK_CLUSTERING_MIN_DOCS": "0",
        }
        settings = Settings.from_env(base_env)
        self.assertEqual(settings.clustering_engine, "spark")
        self.assertEqual(settings.spark_clustering_min_docs, 0)

        with self.assertRaises(ValueError):
            Settings.from_env({**base_env, "PROCESSOR_CLUSTERING_ENGINE": "bogus"})
        with self.assertRaises(ValueError):
            Settings.from_env({**base_env, "PROCESSOR_SPARK_CLUSTERING_MIN_DOCS": "-1"})


class SparkClusteringParityTests(unittest.TestCase):
    """Verify exact numerical and clustering parity between Spark local[2] and single-node baseline."""

    spark: SparkSession

    @classmethod
    def setUpClass(cls) -> None:
        """Start one shared local[2] Spark session for all parity tests."""

        os.environ.setdefault("PYSPARK_PYTHON", "python")
        cls.spark = (
            SparkSession.builder.master("local[2]")
            .appName("test-spark-clustering-parity")
            .config("spark.ui.enabled", "false")
            .config("spark.sql.shuffle.partitions", "4")
            .getOrCreate()
        )
        cls.spark.sparkContext.setLogLevel("ERROR")

    @classmethod
    def tearDownClass(cls) -> None:
        """Stop the shared Spark session."""

        cls.spark.stop()

    def test_distributed_features_match_baseline_exactly(self) -> None:
        """Distributed embedding centering and TF-IDF match `build_run_features` across multiple blocks."""

        texts, embeddings, tokens = _make_clustered_corpus(seed=11)
        baseline = build_run_features(embeddings, texts, tokens, min_df=3, max_df=0.80, max_features=20)

        raw_rdd, n_docs, n_blocks = distribute_raw_blocks(
            self.spark,
            embeddings,
            texts,
            tokens,
            block_size=32,
        )
        dist = build_distributed_features(
            self.spark,
            raw_rdd,
            n_docs=n_docs,
            n_blocks=n_blocks,
            emb_dim=embeddings.shape[1],
            min_df=3,
            max_df=0.80,
            max_features=20,
        )
        try:
            blocks = sorted(dist.blocks_rdd.collect(), key=lambda pair: pair[0])
            emb_full = np.vstack([blk.emb_centered for _bid, blk in blocks])
            tfidf_full = sparse.vstack([blk.tfidf for _bid, blk in blocks], format="csr")
        finally:
            dist.unpersist()

        self.assertEqual(emb_full.shape, baseline.emb_centered.shape)
        np.testing.assert_allclose(emb_full, baseline.emb_centered, atol=1e-5, rtol=1e-5)
        self.assertEqual(tfidf_full.shape, baseline.tfidf.shape)
        np.testing.assert_allclose(tfidf_full.toarray(), baseline.tfidf.toarray(), atol=1e-5, rtol=1e-5)

    def test_distributed_hybrid_snn_graph_matches_baseline_all_modes(self) -> None:
        """Distributed block-pair top-k and SNN graph match `build_hybrid_knn_graph` for every graph_mode."""

        texts, embeddings, tokens = _make_clustered_corpus(seed=23)
        baseline_feats = build_run_features(embeddings, texts, tokens, min_df=3, max_df=0.80, max_features=50)

        raw_rdd, n_docs, n_blocks = distribute_raw_blocks(
            self.spark,
            embeddings,
            texts,
            tokens,
            block_size=29,
        )
        dist_feats = build_distributed_features(
            self.spark,
            raw_rdd,
            n_docs=n_docs,
            n_blocks=n_blocks,
            emb_dim=embeddings.shape[1],
            min_df=3,
            max_df=0.80,
            max_features=50,
        )
        try:
            for mode in ("snn", "symmetric", "mutual", "mutual_snn"):
                base_adj = build_hybrid_knn_graph(
                    baseline_feats,
                    k=12,
                    lexical_weight=0.35,
                    sim_min=0.25,
                    graph_mode=mode,
                    snn_power=1.0,
                    block_size=29,
                )
                edges_rdd = build_distributed_hybrid_snn_graph(
                    dist_feats,
                    k=12,
                    lexical_weight=0.35,
                    sim_min=0.25,
                    graph_mode=mode,
                    snn_power=1.0,
                )
                try:
                    spark_adj = edges_rdd_to_csr(edges_rdd, n_docs)
                finally:
                    edges_rdd.unpersist(blocking=False)

                diff = np.abs((spark_adj - base_adj).toarray()).max() if base_adj.nnz or spark_adj.nnz else 0.0
                self.assertLess(diff, 1e-4, f"graph_mode={mode} max abs diff {diff}")
        finally:
            dist_feats.unpersist()

    def test_spark_cluster_documents_end_to_end_matches_baseline(self) -> None:
        """Full Spark valley_carve pipeline matches baseline partition (ARI=1.0) and reports phases/timings."""

        texts, embeddings, tokens = _make_clustered_corpus(seed=31)
        params = default_benchmark_params(seed=42)

        baseline_res = cluster_documents(texts, embeddings, params, tokens=tokens)
        phases: list[str] = []
        timings: list[SparkClusteringTimings] = []
        spark_res = spark_cluster_documents(
            self.spark,
            texts,
            embeddings,
            params,
            tokens=tokens,
            on_phase=lambda phase, _sec: phases.append(phase),
            block_size=37,
            timings_out=timings,
        )

        self.assertEqual(phases, ["graph", "valley_carve", "keywords", "validity"])
        self.assertEqual(len(timings), 1)
        self.assertGreaterEqual(timings[0].total_s, 0.0)
        self.assertEqual(len(spark_res.clusters), len(baseline_res.clusters))
        self.assertEqual(len(spark_res.labels), len(baseline_res.labels))
        ari = adjusted_rand_score(baseline_res.labels, spark_res.labels)
        self.assertGreaterEqual(ari, 0.999)

    def test_benchmark_harness_compares_local_and_spark_cleanly(self) -> None:
        """Benchmark harness runs local and Spark side-by-side on synthetic data with ARI >= 0.99."""

        texts, embeddings, tokens = generate_synthetic_corpus(180, emb_dim=64, n_topics=4, seed=7)
        report = compare_local_vs_spark(
            self.spark,
            texts,
            embeddings,
            tokens,
            seed=42,
            block_size=45,
        )
        self.assertEqual(report.n_docs, 180)
        self.assertGreaterEqual(report.ari, 0.99)
        self.assertEqual(report.local_clusters, report.spark_clusters)
        self.assertIn("graph_s", report.spark_timings)


if __name__ == "__main__":
    unittest.main()
