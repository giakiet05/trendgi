"""Clustering strategies (ADR-0048): equivalence with the former hard-coded paths, size gate and registry."""

from __future__ import annotations

import dataclasses
import inspect
import unittest

import numpy as np
from pydantic import ValidationError
from trend_processor.processing.clustering import (
    cluster,
    cluster_documents,
    describe,
    merge,
    reduce,
    too_few_documents,
)
from trend_processor.processing.clustering_strategies import (
    CLUSTERING_STRATEGIES,
    HdbscanStrategy,
    ValleyCarveStrategy,
    drop_small_clusters,
    strategy_for,
    valley_carve_config,
)
from trend_processor.processing.graph_clustering import (
    ValleyCarveConfig,
    build_hybrid_knn_graph,
    build_run_features,
    valley_carve_cluster,
)
from trend_processor.processing.story_fragments import merge_repeated_story_fragments
from trend_processor.worker.schemas import (
    LifecycleParameters,
    ProcessingParameters,
    ScoreParameters,
    ValleyCarveParameters,
)


def _params(**overrides: object) -> ProcessingParameters:
    """Build valid ProcessingParameters with optional field overrides."""

    base: dict[str, object] = {
        "max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 12,
        "min_cluster_size": 10, "min_samples": 5, "umap_neighbors": 10, "umap_components": 5, "seed": 42,
        "topic_match_threshold": 0.75, "topic_match_mode": "shared_items", "score": ScoreParameters(),
        "lifecycle": LifecycleParameters(min_items_enough_data=10, min_channels_spread=3, change_ratio=1.5,
                                         stable_observations=3, falling_windows_to_end=2),
    }
    base.update(overrides)
    return ProcessingParameters.model_validate(base)


def _story_fixture() -> tuple[list[str], np.ndarray, list[str]]:
    """130 posts of one story (30 copies), a 22-post event and five 100-post backgrounds (test_graph_clustering)."""

    rng = np.random.default_rng(73)
    dim = 16
    parent_center = np.eye(1, dim, 0, dtype=np.float32)[0]
    parent = parent_center + rng.normal(0.0, 0.025, size=(100, dim)).astype(np.float32)
    copy_center = parent_center * 0.92
    copy_center[1] = np.sqrt(1.0 - 0.92**2)
    copies = np.repeat(copy_center[None, :], 30, axis=0)
    event = np.repeat(np.eye(1, dim, 2, dtype=np.float32), 22, axis=0)
    background = [np.eye(1, dim, axis, dtype=np.float32)
                  + rng.normal(0.0, 0.025, size=(100, dim)).astype(np.float32) for axis in range(3, 8)]
    embeddings = np.vstack([parent, copies, event, *background])
    embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
    texts = ([f"Organ donation law report {index}" for index in range(100)]
             + ["Repeated clarification of organ donation law"] * 30
             + [f"ECCO factory closure report {index}" for index in range(22)]
             + [f"Unrelated background {axis} report {index}" for axis in range(5) for index in range(100)])
    tokens = (["organ_donation tissue law"] * 130 + ["ecco factory closure"] * 22
              + [f"background_{axis} subject_{axis} report_{axis}" for axis in range(5) for _ in range(100)])
    return texts, embeddings, tokens


def _carve_fixture() -> tuple[list[str], np.ndarray, list[str]]:
    """A 90-post topic, a 70-post container and a 24-post event carved out of it (test_graph_clustering)."""

    rng = np.random.default_rng(7)
    dim = 32
    mu_a = np.zeros(dim, dtype=np.float32)
    mu_a[0] = 1.0
    mu_b = np.zeros(dim, dtype=np.float32)
    mu_b[1] = 1.0
    mu_c = np.zeros(dim, dtype=np.float32)
    mu_c[1], mu_c[2] = 0.55, 0.835
    embeddings = np.vstack([mu_a + rng.normal(0.0, 0.08, size=(90, dim)).astype(np.float32),
                            mu_b + rng.normal(0.0, 0.14, size=(70, dim)).astype(np.float32),
                            mu_c + rng.normal(0.0, 0.04, size=(24, dim)).astype(np.float32)])
    embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
    tokens = (["bigbang concert stage music"] * 90 + ["lao_dong thuong_tet cong_ty luong"] * 70
              + ["ecco giai_the nha_may cong_nhan"] * 24)
    return list(tokens), embeddings, tokens


def _legacy_valley_labels(texts: list[str], embeddings: np.ndarray, tokens: list[str], seed: int) -> np.ndarray:
    """The valley_carve path exactly as `cluster_documents` ran it before ADR-0048 (hard-coded defaults)."""

    config = ValleyCarveConfig()
    features = build_run_features(embeddings, texts, tokens, min_df=config.min_df, max_df=config.max_df,
                                  max_features=config.max_features)
    adj = build_hybrid_knn_graph(features, k=config.k, lexical_weight=config.lexical_weight, sim_min=config.sim_min,
                                 graph_mode=config.graph_mode, snn_power=config.snn_power, block_size=config.block_size)
    labels = valley_carve_cluster(adj, features, seed=seed, config=config, stages={})
    return merge_repeated_story_fragments(labels, features, texts)


class DefaultsTests(unittest.TestCase):
    """The configurable defaults equal the values that used to be hard-coded."""

    def test_valley_carve_defaults_match_former_config_and_fragment_thresholds(self) -> None:
        """Every ValleyCarveConfig field and fragment threshold keeps its former default."""

        defaults = ValleyCarveParameters()
        self.assertEqual(valley_carve_config(defaults), ValleyCarveConfig())
        for f in dataclasses.fields(ValleyCarveConfig):
            self.assertEqual(getattr(defaults, f.name), f.default, f.name)
        signature = inspect.signature(merge_repeated_story_fragments).parameters
        self.assertEqual(defaults.fragment_min_emb, signature["min_emb"].default)
        self.assertEqual(defaults.fragment_min_lex, signature["min_lex"].default)
        self.assertEqual(defaults.fragment_min_duplicate_share, signature["min_duplicate_share"].default)
        self.assertEqual(defaults.min_topic_size, ValleyCarveConfig().min_sub_size)

    def test_runs_without_block_read_defaults_and_bad_values_fail(self) -> None:
        """Old snapshots validate with defaults; out-of-range, wrongly typed and unknown keys are rejected."""

        self.assertEqual(_params().valley_carve, ValleyCarveParameters())
        self.assertEqual(_params(valley_carve={"min_topic_size": 50}).valley_carve.min_topic_size, 50)
        for bad in ({"k": 1}, {"min_topic_size": 1}, {"max_df": 0}, {"graph_mode": "dense"}, {"k": "20"},
                    {"unknown": 1}, {"fragment_min_duplicate_share": 0}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                _params(valley_carve=bad)


class EquivalenceTests(unittest.TestCase):
    """With default parameters the strategies reproduce the former code paths label for label."""

    def test_valley_carve_strategy_matches_former_hard_coded_path(self) -> None:
        """Partition and final cluster_documents labels equal the legacy ValleyCarveConfig() path."""

        params = _params(clustering_method="valley_carve")
        for name, (texts, embeddings, tokens) in {"story": _story_fixture(), "carve": _carve_fixture()}.items():
            with self.subTest(fixture=name):
                legacy = _legacy_valley_labels(texts, embeddings, tokens, params.seed)
                self.assertGreaterEqual(len(set(legacy.tolist()) - {-1}), 2)
                partition = ValleyCarveStrategy().partition(texts, embeddings, params, reducer=None,
                                                            phase_done=lambda _name: None, tokens=tokens, ages_hours=None)
                np.testing.assert_array_equal(partition.labels, legacy)
                expected = describe(texts, embeddings, legacy, params, tokens)
                result = cluster_documents(texts, embeddings, params, tokens=tokens)
                self.assertEqual(result.labels, expected.labels)
                self.assertEqual([c.members for c in result.clusters], [c.members for c in expected.clusters])
                self.assertEqual(set(result.stages), {"coarse_labels", "carved"})

    def test_hdbscan_strategy_matches_former_path(self) -> None:
        """reduce -> cluster -> merge -> describe gives the labels cluster_documents gives through the strategy."""

        rng = np.random.default_rng(1)
        centers = np.eye(4, dtype=np.float32)
        texts, vectors = [], []
        for index, (text, size) in enumerate((("giá vàng tăng", 30), ("bão số năm", 25), ("hiến tạng", 20))):
            for item in range(size):
                texts.append(f"{text} tin {item}")
                vector = centers[index] + rng.normal(0, 0.03, 4).astype(np.float32)
                vectors.append(vector / np.linalg.norm(vector))
        embeddings = np.stack(vectors).astype(np.float32)
        for overrides in ({}, {"reduction": "pca"}):
            with self.subTest(**overrides):
                params = _params(**overrides)
                reduced = reduce(embeddings, params)
                legacy = describe(texts, embeddings, merge(cluster(reduced, params), embeddings, params, reduced, None), params)
                phases: list[str] = []
                result = cluster_documents(texts, embeddings, params, on_phase=lambda name, _s: phases.append(name))
                self.assertEqual(result.labels, legacy.labels)
                self.assertEqual(len(result.clusters), 3)
                self.assertEqual(phases, ["umap", "hdbscan", "merge", "keywords", "validity"])
                self.assertIn("dbcv_milli", result.validity)
                self.assertEqual(result.stages, {})


class SizeGateTests(unittest.TestCase):
    """valley_carve.min_topic_size turns smaller final clusters into outliers."""

    def test_drop_small_clusters_boundaries(self) -> None:
        """Clusters below the gate become -1; clusters at or above it keep their labels."""

        labels = np.asarray([0] * 4 + [1] * 5 + [2] * 6 + [-1] * 2)
        np.testing.assert_array_equal(drop_small_clusters(labels, 5), [-1] * 4 + [1] * 5 + [2] * 6 + [-1] * 2)
        np.testing.assert_array_equal(drop_small_clusters(labels, 4), labels)
        np.testing.assert_array_equal(drop_small_clusters(labels, 7), [-1] * len(labels))
        np.testing.assert_array_equal(drop_small_clusters(np.asarray([-1, -1]), 5), [-1, -1])
        self.assertEqual(labels[0], 0, "the input must not be modified")

    def test_min_topic_size_drops_the_22_post_event_only_above_22(self) -> None:
        """The 22-post event survives at 22 and becomes outliers at 23; larger clusters are untouched."""

        texts, embeddings, tokens = _story_fixture()
        at = cluster_documents(texts, embeddings, _params(clustering_method="valley_carve",
                                                          valley_carve={"min_topic_size": 22}), tokens=tokens)
        above = cluster_documents(texts, embeddings, _params(clustering_method="valley_carve",
                                                             valley_carve={"min_topic_size": 23}), tokens=tokens)
        self.assertGreaterEqual(at.labels[130], 0)
        self.assertEqual(set(at.labels[130:152]), {at.labels[130]})
        self.assertEqual(set(above.labels[130:152]), {-1})
        self.assertEqual(len(above.clusters), len(at.clusters) - 1)
        self.assertEqual(sorted(len(c.members) for c in above.clusters),
                         sorted(len(c.members) for c in at.clusters if len(c.members) != 22))

    def test_min_documents_follows_the_gate(self) -> None:
        """A window smaller than min_topic_size is skipped; HDBSCAN keeps its former minimum."""

        valley = _params(clustering_method="valley_carve", valley_carve={"min_topic_size": 50})
        self.assertEqual(strategy_for(valley).min_documents(valley), 50)
        self.assertTrue(too_few_documents(49, valley))
        self.assertFalse(too_few_documents(50, valley))
        hdbscan = _params(min_cluster_size=10, umap_neighbors=15)
        self.assertEqual(strategy_for(hdbscan).min_documents(hdbscan), 16)
        result = cluster_documents(["a"] * 49, np.eye(49, 8, dtype=np.float32), valley)
        self.assertEqual(result.skipped_reason, "TOO_FEW_DOCUMENTS")


class RegistryTests(unittest.TestCase):
    """The registry resolves every allowed method and rejects unknown ones."""

    def test_registry_covers_allowed_methods_and_rejects_unknown(self) -> None:
        """Each Literal value has a strategy; a name outside the registry raises a clear error."""

        allowed = set(ProcessingParameters.model_fields["clustering_method"].annotation.__args__)
        self.assertEqual(set(CLUSTERING_STRATEGIES), allowed)
        self.assertIsInstance(strategy_for(_params()), HdbscanStrategy)
        self.assertIsInstance(strategy_for(_params(clustering_method="valley_carve")), ValleyCarveStrategy)
        with self.assertRaisesRegex(ValueError, "unknown clustering method 'spark'"):
            strategy_for(_params().model_copy(update={"clustering_method": "spark"}))

    def test_replay_stages(self) -> None:
        """HDBSCAN records no stages; valley_carve replays the same labels with its stages."""

        texts, embeddings, tokens = _carve_fixture()
        params = _params(clustering_method="valley_carve")
        self.assertIsNone(HdbscanStrategy().replay_stages(texts, embeddings, params, tokens=tokens))
        replay = ValleyCarveStrategy().replay_stages(texts, embeddings, params, tokens=tokens)
        assert replay is not None
        np.testing.assert_array_equal(replay.labels, _legacy_valley_labels(texts, embeddings, tokens, params.seed))
        self.assertEqual(len(replay.stages["coarse_labels"]), len(texts))
        tiny = ValleyCarveStrategy().replay_stages(texts[:5], embeddings[:5], params, tokens=tokens[:5])
        assert tiny is not None
        np.testing.assert_array_equal(tiny.labels, [-1] * 5)
        self.assertEqual(tiny.stages, {})


if __name__ == "__main__":
    unittest.main()
