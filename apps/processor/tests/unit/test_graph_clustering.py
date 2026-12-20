"""Unit tests for two-scale density-valley graph clustering and SmartMatch rules (ADR-0042)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

import numpy as np
from trend_processor.processing.clustering import cluster_documents
from trend_processor.processing.graph_clustering import (
    ValleyCarveConfig,
    build_hybrid_knn_graph,
    build_run_features,
    cpm_communities,
    louvain_communities,
    valley_carve_cluster,
)
from trend_processor.processing.matching import (
    Match,
    guard_merged_clusters,
    lexical_cosine,
    match_by_shared_items,
    top_term_weights,
)
from trend_processor.steps.match_topics import _assign_documents
from trend_processor.storage.processing import EligibleDocument
from trend_processor.worker.schemas import (
    LifecycleParameters,
    ProcessingParameters,
    ScoreParameters,
)


def _params(**overrides: object) -> ProcessingParameters:
    """Build valid ProcessingParameters with optional field overrides for unit tests."""

    base: dict[str, object] = {
        "max_item_age_hours": 720,
        "cluster_window_hours": 168,
        "trend_window_hours": 6,
        "baseline_windows": 12,
        "min_cluster_size": 100,
        "min_samples": 5,
        "umap_neighbors": 10,
        "umap_components": 5,
        "seed": 42,
        "topic_match_threshold": 0.75,
        "topic_match_mode": "shared_items",
        "score": ScoreParameters(),
        "lifecycle": LifecycleParameters(
            min_items_enough_data=10,
            min_channels_spread=3,
            change_ratio=1.5,
            stable_observations=3,
            falling_windows_to_end=2,
        ),
    }
    base.update(overrides)
    return ProcessingParameters.model_validate(base)


class GraphClusteringTests(unittest.TestCase):
    """Tests for hybrid SNN graph construction, community detection, and valley carving."""

    def test_hybrid_snn_graph_and_valley_carve_separates_small_event_from_container(self) -> None:
        """A tight valley-separated sub-event is carved out while a large cohesive topic stays intact."""

        rng = np.random.default_rng(7)
        dim = 32
        # Large homogeneous topic A (90 docs)
        mu_a = np.zeros(dim, dtype=np.float32)
        mu_a[0] = 1.0
        emb_a = mu_a + rng.normal(0.0, 0.08, size=(90, dim)).astype(np.float32)
        tok_a = ["bigbang concert stage music" for _ in range(90)]

        # Container B (70 docs) + tight embedded sub-event C (24 docs) sharing a weak semantic bridge
        mu_b = np.zeros(dim, dtype=np.float32)
        mu_b[1] = 1.0
        emb_b = mu_b + rng.normal(0.0, 0.14, size=(70, dim)).astype(np.float32)
        tok_b = ["lao_dong thuong_tet cong_ty luong" for _ in range(70)]

        mu_c = np.zeros(dim, dtype=np.float32)
        mu_c[1] = 0.55
        mu_c[2] = 0.835
        emb_c = mu_c + rng.normal(0.0, 0.04, size=(24, dim)).astype(np.float32)
        tok_c = ["ecco giai_the nha_may cong_nhan" for _ in range(24)]

        embeddings = np.vstack([emb_a, emb_b, emb_c])
        embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
        tokens = tok_a + tok_b + tok_c
        texts = list(tokens)

        feats = build_run_features(embeddings, texts, tokens)
        adj = build_hybrid_knn_graph(feats, k=15, lexical_weight=0.35, sim_min=0.30, graph_mode="snn", block_size=64)
        self.assertEqual(adj.shape, (184, 184))
        self.assertEqual(adj.diagonal().sum(), 0.0)

        labels = valley_carve_cluster(adj, feats, seed=42, config=ValleyCarveConfig(k=15, block_size=64))
        stages = {}
        recorded = valley_carve_cluster(adj, feats, seed=42, config=ValleyCarveConfig(k=15, block_size=64), stages=stages)
        np.testing.assert_array_equal(labels, recorded)
        self.assertEqual(len(stages["coarse_labels"]), len(labels))
        lbl_a = set(labels[:90].tolist()) - {-1}
        lbl_b = set(labels[90:160].tolist()) - {-1}
        lbl_c = set(labels[160:].tolist()) - {-1}
        self.assertEqual(len(lbl_a), 1, f"large topic A fragmented: {lbl_a}")
        self.assertEqual(len(lbl_c), 1, f"small event C not unified: {lbl_c}")
        self.assertTrue(lbl_c.isdisjoint(lbl_b), f"small event C merged into container B: {lbl_c} vs {lbl_b}")
        self.assertTrue(lbl_c.isdisjoint(lbl_a))

    def test_cluster_documents_runs_valley_carve_end_to_end(self) -> None:
        """`cluster_documents` dispatches `valley_carve` cleanly and reports expected phases and validity."""

        rng = np.random.default_rng(11)
        dim = 16
        c1 = np.eye(1, dim, 0, dtype=np.float32) + rng.normal(0.0, 0.05, size=(30, dim)).astype(np.float32)
        c2 = np.eye(1, dim, 1, dtype=np.float32) + rng.normal(0.0, 0.05, size=(30, dim)).astype(np.float32)
        emb = np.vstack([c1, c2])
        emb /= np.linalg.norm(emb, axis=1, keepdims=True)
        texts = ["ecco giai the nha may"] * 30 + ["olympia chung ket vo dich"] * 30
        tokens = ["ecco giai_the nha_may"] * 30 + ["olympia chung_ket vo_dich"] * 30

        phases: list[str] = []
        result = cluster_documents(
            texts,
            emb,
            _params(clustering_method="valley_carve"),
            on_phase=lambda name, _sec: phases.append(name),
            tokens=tokens,
        )
        self.assertIsNone(result.skipped_reason)
        self.assertEqual(phases, ["graph", "valley_carve", "keywords", "validity"])
        self.assertEqual(len(result.clusters), 2)
        self.assertIn("silhouette_milli", result.validity)
        self.assertNotIn("dbcv_milli", result.validity)

    def test_louvain_and_cpm_handle_empty_graphs(self) -> None:
        """Empty and edgeless graphs return trivial partitions without error."""

        feats = build_run_features(np.zeros((0, 4), dtype=np.float32), [], [])
        adj = build_hybrid_knn_graph(feats)
        self.assertEqual(len(louvain_communities(adj)), 0)
        self.assertEqual(len(cpm_communities(adj)), 0)
        self.assertEqual(len(valley_carve_cluster(adj, feats)), 0)

    def test_cluster_documents_consolidates_copied_story_without_losing_small_event(self) -> None:
        """The production graph path joins 30 copied posts to 100 originals and keeps a 22-post event separate."""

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

        result = cluster_documents(texts, embeddings, _params(clustering_method="valley_carve"), tokens=tokens)

        parent_label = result.labels[0]
        event_label = result.labels[130]
        self.assertGreaterEqual(parent_label, 0)
        self.assertGreaterEqual(event_label, 0)
        self.assertEqual(set(result.labels[:130]), {parent_label})
        self.assertEqual(set(result.labels[130:152]), {event_label})
        self.assertNotEqual(parent_label, event_label)
        self.assertEqual(len(result.labels), len(texts))

    def test_snn_overlap_counts_matches_exact_set_intersection(self) -> None:
        """SciPy sparse SNN overlap counts match exact neighbor-set intersection on every edge."""

        from scipy import sparse
        from trend_processor.processing.graph_clustering import _snn_overlap_counts

        rng = np.random.default_rng(123)
        n, k = 120, 15
        rows = np.repeat(np.arange(n, dtype=np.int32), k)
        cols = rng.integers(0, n, size=n * k, dtype=np.int32)
        vals = rng.uniform(0.35, 1.0, size=n * k).astype(np.float32)

        directed = sparse.csr_matrix((vals, (rows, cols)), shape=(n, n), dtype=np.float32)
        directed.setdiag(0.0)
        directed.eliminate_zeros()
        coo = ((directed + directed.T) * np.float32(0.5)).tocoo()

        actual = _snn_overlap_counts(directed, coo.row.astype(np.int32), coo.col.astype(np.int32), chunk_size=128)
        neighbor_sets = [set(directed.getrow(i).indices.tolist()) for i in range(n)]
        expected = np.array([len(neighbor_sets[u] & neighbor_sets[v]) for u, v in zip(coo.row, coo.col, strict=True)], dtype=np.int32)
        np.testing.assert_array_equal(actual, expected)

    def test_igraph_louvain_and_leiden_cpm_are_deterministic(self) -> None:
        """Repeated calls with the same seed return identical community labels."""

        rng = np.random.default_rng(7)
        dim = 32
        mu_a = np.eye(1, dim, 0, dtype=np.float32)[0]
        emb_a = mu_a + rng.normal(0.0, 0.08, size=(60, dim)).astype(np.float32)
        mu_b = np.eye(1, dim, 1, dtype=np.float32)[0]
        emb_b = mu_b + rng.normal(0.0, 0.08, size=(60, dim)).astype(np.float32)
        embeddings = np.vstack([emb_a, emb_b])
        embeddings /= np.linalg.norm(embeddings, axis=1, keepdims=True)
        tokens = ["bigbang concert stage music"] * 60 + ["ecco giai_the nha_may"] * 60
        feats = build_run_features(embeddings, tokens, tokens)
        adj = build_hybrid_knn_graph(feats, k=15, lexical_weight=0.35, sim_min=0.30, graph_mode="snn", block_size=64)

        np.testing.assert_array_equal(louvain_communities(adj, resolution=0.8, seed=42), louvain_communities(adj, resolution=0.8, seed=42))
        np.testing.assert_array_equal(cpm_communities(adj, gamma_cpm=0.02, seed=42), cpm_communities(adj, gamma_cpm=0.02, seed=42))


class SmartMatchTests(unittest.TestCase):
    """Tests for two-sided continuation floor, lexical split-join guard, remnant drop, and guard bugfix."""

    def test_min_topic_share_blocks_container_id_hijacking(self) -> None:
        """A small carved cluster holding <25% of a container's items opens a new topic instead of hijacking its ID."""

        topic_items = {"diplomacy_t": {f"d{i}" for i in range(110)}}
        cluster_items = {0: {f"d{i}" for i in range(12)} | {f"l{i}" for i in range(16)}}
        matches = match_by_shared_items(
            cluster_items,
            topic_items,
            min_overlap=0.20,
            min_topic_share=0.25,
            run_id="run-55",
        )
        self.assertEqual(len(matches), 1)
        self.assertTrue(matches[0].is_new)
        self.assertNotEqual(matches[0].topic_id, "diplomacy_t")

    def test_join_min_lex_cos_blocks_distinct_event_but_allows_same_story(self) -> None:
        """Lexical split-join guard joins same-story fragments while keeping lexically distinct events separate."""

        base = np.zeros(8, dtype=np.float32)
        base[0] = 1.0
        same_story = base.copy()
        same_story[1] = 0.25
        same_story /= np.linalg.norm(same_story)
        distinct_event = base.copy()
        distinct_event[2] = 0.25
        distinct_event /= np.linalg.norm(distinct_event)
        other_a = np.eye(1, 8, 5, dtype=np.float32)[0]
        other_b = np.eye(1, 8, 6, dtype=np.float32)[0]

        topic_items = {"t1": {f"a{i}" for i in range(100)} | {f"b{i}" for i in range(30)} | {f"c{i}" for i in range(30)}}
        cluster_items = {
            0: {f"a{i}" for i in range(100)},
            1: {f"b{i}" for i in range(30)},
            2: {f"c{i}" for i in range(30)},
            3: {f"x{i}" for i in range(40)},
            4: {f"y{i}" for i in range(40)},
        }
        cluster_lex = {
            0: top_term_weights(["bigbang concert stage"] * 10),
            1: top_term_weights(["bigbang concert music"] * 10),
            2: top_term_weights(["ecco giai_the nha_may"] * 10),
            3: top_term_weights(["bong_da"] * 10),
            4: top_term_weights(["thoi_tiet"] * 10),
        }
        self.assertGreater(lexical_cosine(cluster_lex[0], cluster_lex[1]), 0.5)
        self.assertEqual(lexical_cosine(cluster_lex[0], cluster_lex[2]), 0.0)

        matches = match_by_shared_items(
            cluster_items,
            topic_items,
            min_overlap=0.20,
            min_topic_share=0.25,
            join_min_overlap=0.50,
            join_min_cos=0.55,
            join_min_lex_cos=0.30,
            centroids={0: base, 1: same_story, 2: distinct_event, 3: other_a, 4: other_b},
            cluster_lex=cluster_lex,
            run_id="run-2",
        )
        by_label = {m.label: m for m in matches}
        self.assertEqual(by_label[0].topic_id, "t1")
        self.assertEqual(by_label[1].topic_id, "t1")
        self.assertTrue(by_label[1].joined)
        self.assertTrue(by_label[2].is_new)

    def test_guard_merged_clusters_does_not_fire_trending_override_when_trend_min_items_is_zero(self) -> None:
        """Regression test for matching.py:377 bug: trend_min_items=0 must disable the single-topic trending rule."""

        topic_items = {
            "trending_t": {f"a{i}" for i in range(40)},
            "winner_t": {f"b{i}" for i in range(10)},
        }
        cluster_items = {
            0: {f"a{i}" for i in range(35)} | {f"b{i}" for i in range(10)} | {f"n{i}" for i in range(55)},
        }
        guarded = guard_merged_clusters(
            cluster_items,
            topic_items,
            chosen={0: "winner_t"},
            recency={"trending_t": "0001", "winner_t": "0001"},
            min_items=30,
            min_share=0.30,
            trending={"trending_t"},
            trend_min_items=0,
        )
        self.assertEqual(guarded, {})

    def test_assign_documents_drops_small_remnant_of_guarded_cluster(self) -> None:
        """Unmoved remnants smaller than `drop_remnant_below` become outliers instead of a tiny residual topic."""

        now = datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc)
        docs = [EligibleDocument(f"doc{i}", f"item{i}", "news", now, "", None) for i in range(25)]
        clusters = [{"label": 0, "members": [doc.id for doc in docs]}]
        matches = [Match(0, "new_topic", None)]
        guarded = {0: {f"item{i}": "old_a" if i < 10 else "old_b" for i in range(20)}}  # 5 remnant docs < 15

        assigned = _assign_documents(clusters, docs, matches, guarded, drop_remnant_below=15)
        self.assertEqual(len(assigned), 20)
        self.assertNotIn("new_topic", set(assigned.values()))
        for i in range(20, 25):
            self.assertNotIn(f"doc{i}", assigned)

    def test_assign_documents_drops_new_topic_remnant_below_min_new_topic_size(self) -> None:
        """A guarded cluster cannot open a brand-new topic from a remnant smaller than `min_new_topic_size`."""

        now = datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc)
        docs = [EligibleDocument(f"doc{i}", f"item{i}", "news", now, "", None) for i in range(120)]
        clusters = [{"label": 0, "members": [doc.id for doc in docs]}]
        matches = [Match(0, "new_topic", None)]
        guarded = {0: {f"item{i}": "old_a" if i < 40 else "old_b" for i in range(81)}}  # 39 remnant docs

        assigned = _assign_documents(clusters, docs, matches, guarded, drop_remnant_below=15, min_new_topic_size=100)
        self.assertEqual(len(assigned), 81)
        self.assertNotIn("new_topic", set(assigned.values()))
        for i in range(81, 120):
            self.assertNotIn(f"doc{i}", assigned)

    def test_assign_documents_keeps_new_topic_remnant_meeting_min_new_topic_size(self) -> None:
        """A guarded cluster whose remnant meets `min_new_topic_size` still opens a new topic."""

        now = datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc)
        docs = [EligibleDocument(f"doc{i}", f"item{i}", "news", now, "", None) for i in range(180)]
        clusters = [{"label": 0, "members": [doc.id for doc in docs]}]
        matches = [Match(0, "new_topic", None)]
        guarded = {0: {f"item{i}": "old_a" if i < 40 else "old_b" for i in range(80)}}  # 100 remnant docs

        assigned = _assign_documents(clusters, docs, matches, guarded, drop_remnant_below=15, min_new_topic_size=100)
        self.assertEqual(len(assigned), 180)
        self.assertEqual(sum(1 for tid in assigned.values() if tid == "new_topic"), 100)

    def test_assign_documents_keeps_existing_topic_remnant_above_drop_below(self) -> None:
        """An existing matched topic keeps its remnant when it exceeds `drop_remnant_below`, even below `min_new_topic_size`."""

        now = datetime(2026, 11, 3, 5, 0, tzinfo=timezone.utc)
        docs = [EligibleDocument(f"doc{i}", f"item{i}", "news", now, "", None) for i in range(120)]
        clusters = [{"label": 0, "members": [doc.id for doc in docs]}]
        matches = [Match(0, "existing_topic", 0.6)]
        guarded = {0: {f"item{i}": "old_a" if i < 40 else "old_b" for i in range(81)}}  # 39 remnant docs

        assigned = _assign_documents(clusters, docs, matches, guarded, drop_remnant_below=15, min_new_topic_size=100)
        self.assertEqual(len(assigned), 120)
        self.assertEqual(sum(1 for tid in assigned.values() if tid == "existing_topic"), 39)


if __name__ == "__main__":
    unittest.main()
