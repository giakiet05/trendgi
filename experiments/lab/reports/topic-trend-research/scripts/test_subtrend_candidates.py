"""Regression tests for offline same-story consolidation without graph connectivity."""

from __future__ import annotations

import unittest

import numpy as np
from scipy import sparse
from trend_processor.processing.graph_clustering import RunFeatures

from subtrend_candidates import merge_same_story


def _features(embedding_rows: np.ndarray, lexical_rows: np.ndarray) -> RunFeatures:
    """Build normalized feature rows while retaining zero-vector edge cases.

    Args:
        embedding_rows: Dense document embeddings with one row per input label.
        lexical_rows: Non-negative document term weights in matching row order.

    Returns:
        Production RunFeatures containing unit rows and unchanged zero vectors.
    """

    embeddings = np.asarray(embedding_rows, dtype=np.float32)
    terms = np.asarray(lexical_rows, dtype=np.float32)
    embedding_norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    term_norms = np.linalg.norm(terms, axis=1, keepdims=True)
    return RunFeatures(
        emb_centered=np.divide(embeddings, embedding_norms, out=np.zeros_like(embeddings), where=embedding_norms > 0),
        tfidf=sparse.csr_matrix(np.divide(terms, term_norms, out=np.zeros_like(terms), where=term_norms > 0)),
    )


class SameStoryCandidateTests(unittest.TestCase):
    """Exercise duplicate satellites, semantic/lexical guards, and anchor stability."""

    def test_duplicate_clique_joins_parent_while_distinct_event_stays_separate(self) -> None:
        """Thirty exact copies join 100 related posts while a separate 22-post event survives."""

        rng = np.random.default_rng(29)
        parent = np.array([1.0, 0.0, 0.0]) + rng.normal(0.0, 0.02, size=(100, 3))
        copies = np.repeat([[0.91, np.sqrt(1.0 - 0.91**2), 0.0]], 30, axis=0)
        distinct = np.repeat([[0.1, 0.0, np.sqrt(0.99)]], 22, axis=0)
        features = _features(
            np.vstack([parent, copies, distinct]),
            np.vstack([np.repeat([[1.0, 0.6, 0.4, 0.0]], 100, axis=0),
                       np.repeat([[0.7, 0.3, 0.0, 0.3]], 30, axis=0),
                       np.repeat([[0.0, 0.0, 0.0, 1.0]], 22, axis=0)]),
        )
        labels = np.array([0] * 100 + [1] * 30 + [2] * 22)
        # Exact copies fill all 20 nearest-neighbor slots despite a related parent.
        similarity = features.emb_centered[100] @ features.emb_centered.T
        similarity[100] = -np.inf
        nearest = np.argsort(similarity)[-20:]
        self.assertTrue(np.all((nearest >= 100) & (nearest < 130)))

        merged = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35)

        np.testing.assert_array_equal(merged[:130], np.zeros(130, dtype=int))
        np.testing.assert_array_equal(merged[130:], np.full(22, 2))
        self.assertEqual(len(np.unique(merged)), 2)

    def test_duplicate_gate_preserves_a_unique_event_despite_high_semantic_and_lexical_similarity(self) -> None:
        """Duplicate evidence absorbs a copied satellite while protecting a related unique-text event."""

        features = _features(
            np.vstack([np.repeat([[1.0, 0.0]], 100, axis=0),
                       np.repeat([[0.91, np.sqrt(1.0 - 0.91**2)]], 30, axis=0),
                       np.repeat([[0.95, np.sqrt(1.0 - 0.95**2)]], 22, axis=0)]),
            np.vstack([np.repeat([[1.0, 0.6, 0.4, 0.0]], 100, axis=0),
                       np.repeat([[0.7, 0.3, 0.0, 0.3]], 30, axis=0),
                       np.repeat([[1.0, 0.6, 0.4, 0.1]], 22, axis=0)]),
        )
        labels = np.array([0] * 100 + [1] * 30 + [2] * 22)
        texts = ([f"Crypto market report {index}" for index in range(100)]
                 + ["Repeated commentary on the crypto market"] * 30
                 + [f"Binance security incident update {index}" for index in range(22)])

        unguarded = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35)
        guarded = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                   texts=texts, min_duplicate_share=0.5)

        np.testing.assert_array_equal(unguarded, np.zeros(152, dtype=int))
        np.testing.assert_array_equal(guarded[:130], np.zeros(130, dtype=int))
        np.testing.assert_array_equal(guarded[130:], np.full(22, 2))

    def test_repeated_fragment_prefers_large_parent_over_closer_unique_intermediate(self) -> None:
        """A repeated family joins the largest eligible parent instead of extending a closer small fragment."""

        angles = np.deg2rad([0.0, 30.0, 32.0])
        centers = np.column_stack([np.cos(angles), np.sin(angles)])
        sizes = [100, 27, 27]
        features = _features(np.repeat(centers, sizes, axis=0), np.ones((sum(sizes), 1)))
        labels = np.repeat([0, 1, 2], sizes)
        texts = ([f"Main story report {index}" for index in range(100)]
                 + [f"Related clarification report {index}" for index in range(27)]
                 + ["The same repeated clarification"] * 27)
        self.assertGreater(float(centers[0] @ centers[2]), 0.79)
        self.assertGreater(float(centers[1] @ centers[2]), float(centers[0] @ centers[2]))

        merged = merge_same_story(labels, features, min_emb=0.79, min_lex=0.25,
                                  texts=texts, min_duplicate_share=0.5)
        closest = merge_same_story(labels, features, min_emb=0.79, min_lex=0.25,
                                   texts=texts, min_duplicate_share=0.5, anchor_priority="closest")

        np.testing.assert_array_equal(merged[:100], np.zeros(100, dtype=int))
        np.testing.assert_array_equal(merged[100:127], np.full(27, 1))
        np.testing.assert_array_equal(merged[127:], np.zeros(27, dtype=int))
        np.testing.assert_array_equal(closest[127:], np.full(27, 1))

    def test_duplicate_gate_normalizes_unicode_case_and_whitespace(self) -> None:
        """NFC, casefold, and whitespace normalization recognize all three copied variants."""

        features = _features(np.ones((7, 2)), np.ones((7, 1)))
        labels = np.array([0] * 4 + [1] * 3)
        texts = ["Report one", "Report two", "Report three", "Report four",
                 "Café  ORGAN\tDONATION", "CAFE\u0301 organ\ndonation", "café organ donation"]

        merged = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                  texts=texts, min_duplicate_share=0.5)

        np.testing.assert_array_equal(merged, np.zeros(7, dtype=int))

    def test_empty_texts_supply_no_duplicate_evidence(self) -> None:
        """Empty analysis texts cannot turn a semantically similar satellite into a copied family."""

        features = _features(np.ones((7, 2)), np.ones((7, 1)))
        labels = np.array([0] * 4 + [1] * 3)
        texts = ["Report one", "Report two", "Report three", "Report four", "", " \t", "\n"]

        merged = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                  texts=texts, min_duplicate_share=0.5)

        np.testing.assert_array_equal(merged, labels)

    def test_missing_text_does_not_inflate_duplicate_share(self) -> None:
        """A single repeated pair among six posts remains below a 50 percent duplicate threshold."""

        features = _features(np.ones((14, 2)), np.ones((14, 1)))
        labels = np.array([0] * 8 + [1] * 6)
        texts = [f"Original report {index}" for index in range(8)] + ["Repeated", " REPEATED ", "", " ", "\n", "\t"]

        merged = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                  texts=texts, min_duplicate_share=0.5)

        np.testing.assert_array_equal(merged, labels)

    def test_duplicate_share_threshold_includes_its_exact_boundary(self) -> None:
        """Two excess copies among four posts meet a 50 percent gate but not a higher one."""

        features = _features(np.ones((9, 2)), np.ones((9, 1)))
        labels = np.array([0] * 5 + [1] * 4)
        texts = [f"Original report {index}" for index in range(5)] + ["Repeated", "Repeated", "Repeated", "Unique"]

        boundary = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                    texts=texts, min_duplicate_share=0.5)
        above = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35,
                                 texts=texts, min_duplicate_share=0.500001)

        np.testing.assert_array_equal(boundary, np.zeros(9, dtype=int))
        np.testing.assert_array_equal(above, labels)

    def test_frozen_anchor_blocks_centroid_chaining_that_dynamic_mode_allows(self) -> None:
        """A-B and B-C similarity must not absorb C when original A-C similarity is too low."""

        angles = np.deg2rad([0.0, 30.0, 45.0])
        centers = np.column_stack([np.cos(angles), np.sin(angles)])
        sizes = [10, 9, 8]
        features = _features(np.repeat(centers, sizes, axis=0), np.ones((sum(sizes), 1)))
        labels = np.repeat([0, 1, 2], sizes)
        self.assertGreater(float(centers[0] @ centers[1]), 0.82)
        self.assertGreater(float(centers[1] @ centers[2]), 0.82)
        self.assertLess(float(centers[0] @ centers[2]), 0.82)

        anchored = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35, mode="anchor")
        dynamic = merge_same_story(labels, features, min_emb=0.82, min_lex=0.35, mode="dynamic")

        np.testing.assert_array_equal(anchored[:19], np.zeros(19, dtype=int))
        np.testing.assert_array_equal(anchored[19:], np.full(8, 2))
        np.testing.assert_array_equal(dynamic, np.zeros(27, dtype=int))

    def test_high_semantic_similarity_cannot_override_disjoint_event_vocabulary(self) -> None:
        """Related events with identical semantic vectors remain separate without lexical agreement."""

        features = _features(np.repeat([[1.0, 0.0]], 5, axis=0),
                             np.array([[1.0, 0.0]] * 3 + [[0.0, 1.0]] * 2))
        labels = np.array([0, 0, 0, 1, 1])

        merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

        np.testing.assert_array_equal(merged, labels)

    def test_shared_vocabulary_cannot_override_distinct_semantics(self) -> None:
        """Two topics sharing all terms stay separate when embedding centroids disagree."""

        features = _features(np.array([[1.0, 0.0]] * 3 + [[0.0, 1.0]] * 2), np.ones((5, 1)))
        labels = np.array([0, 0, 0, 1, 1])

        merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

        np.testing.assert_array_equal(merged, labels)

    def test_outliers_and_inputs_are_preserved_with_nonconsecutive_cluster_ids(self) -> None:
        """Merging changes only a copied label array and preserves every negative outlier label."""

        features = _features(np.ones((5, 2)), np.ones((5, 3)))
        labels = np.array([-1, -2, 7, 7, 3])
        original_labels = labels.copy()
        original_embeddings = features.emb_centered.copy()
        original_terms = features.tfidf.copy()

        merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

        np.testing.assert_array_equal(merged, [-1, -2, 7, 7, 7])
        self.assertFalse(np.shares_memory(merged, labels))
        np.testing.assert_array_equal(labels, original_labels)
        np.testing.assert_array_equal(features.emb_centered, original_embeddings)
        self.assertEqual((features.tfidf != original_terms).nnz, 0)

    def test_empty_all_outlier_and_single_cluster_inputs_are_safe(self) -> None:
        """Inputs with fewer than two clusters return detached labels without fabricating clusters."""

        for labels in (np.array([], dtype=int), np.array([-1, -2]), np.array([4, 4, -1])):
            with self.subTest(labels=labels.tolist()):
                features = _features(np.ones((len(labels), 2)), np.ones((len(labels), 1)))

                merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

                np.testing.assert_array_equal(merged, labels)
                self.assertIsNot(merged, labels)

    def test_zero_or_empty_lexical_vectors_do_not_generate_invalid_values(self) -> None:
        """Missing lexical evidence keeps clusters separate without division warnings or NaNs."""

        labels = np.array([0, 0, 1, 1])
        for vocabulary_size in (0, 3):
            with self.subTest(vocabulary_size=vocabulary_size), np.errstate(all="raise"):
                features = _features(np.ones((4, 2)), np.zeros((4, vocabulary_size)))

                merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

                np.testing.assert_array_equal(merged, labels)
                self.assertTrue(np.isfinite(features.emb_centered).all())
                self.assertTrue(np.isfinite(features.tfidf.data).all())

    def test_zero_embeddings_cannot_merge_on_lexical_evidence_alone(self) -> None:
        """Unavailable semantic evidence remains below a positive embedding threshold."""

        labels = np.array([0, 0, 1, 1])
        with np.errstate(all="raise"):
            features = _features(np.zeros((4, 2)), np.ones((4, 1)))

            merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

        np.testing.assert_array_equal(merged, labels)

    def test_equal_size_anchors_choose_a_stable_original_label(self) -> None:
        """Equal-size equivalent groups use the smaller original label as their stable anchor."""

        features = _features(np.ones((5, 2)), np.ones((5, 1)))
        labels = np.array([9, 9, 4, 4, 8])

        merged = merge_same_story(labels, features, min_emb=0.80, min_lex=0.35)

        np.testing.assert_array_equal(merged, np.full(5, 4))

    def test_invalid_modes_and_cosine_thresholds_are_rejected(self) -> None:
        """Invalid modes and non-finite or out-of-range cutoffs fail before merging."""

        features = _features(np.ones((2, 2)), np.ones((2, 1)))
        for overrides in ({"mode": "unknown"}, {"min_emb": -0.1}, {"min_emb": 1.1},
                          {"min_emb": float("nan")}, {"min_lex": -0.1},
                          {"min_lex": float("inf")}, {"min_duplicate_share": 0.5},
                          {"min_duplicate_share": 0.5, "texts": ["missing second document"]},
                          {"min_duplicate_share": -0.1, "texts": ["one", "two"]},
                          {"min_duplicate_share": float("nan"), "texts": ["one", "two"]}):
            with self.subTest(overrides=overrides):
                kwargs = {"min_emb": 0.80, "min_lex": 0.35, **overrides}
                with self.assertRaises(ValueError):
                    merge_same_story([0, 1], features, **kwargs)


if __name__ == "__main__":
    unittest.main()
