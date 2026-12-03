"""Regression tests for duplicate-heavy story consolidation and its event guards."""

from __future__ import annotations

import unittest

import numpy as np
from scipy import sparse

from trend_processor.processing.graph_clustering import RunFeatures
from trend_processor.processing.story_fragments import merge_repeated_story_fragments


def _features(embedding_rows: np.ndarray, lexical_rows: np.ndarray) -> RunFeatures:
    """Construct normalized feature rows, retaining zero-vector edge cases.

    Args:
        embedding_rows: Dense document embeddings.
        lexical_rows: Non-negative lexical weights in the same row order.

    Returns:
        Production features with unit nonzero rows.
    """

    embeddings = np.asarray(embedding_rows, dtype=np.float32)
    terms = np.asarray(lexical_rows, dtype=np.float32)
    enorm = np.linalg.norm(embeddings, axis=1, keepdims=True)
    tnorm = np.linalg.norm(terms, axis=1, keepdims=True)
    return RunFeatures(
        emb_centered=np.divide(embeddings, enorm, out=np.zeros_like(embeddings), where=enorm > 0),
        tfidf=sparse.csr_matrix(np.divide(terms, tnorm, out=np.zeros_like(terms), where=tnorm > 0)),
    )


class StoryFragmentTests(unittest.TestCase):
    """Protect independent events while consolidating replicated same-story satellites."""

    def test_thirty_copies_join_parent_without_absorbing_an_independent_event(self) -> None:
        """An isolated 30-copy clique joins 100 related posts while a 22-post event remains intact."""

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
        texts = ([f"Main story report {index}" for index in range(100)]
                 + ["Repeated clarification of the main story"] * 30
                 + [f"Independent event update {index}" for index in range(22)])
        similarity = features.emb_centered[100] @ features.emb_centered.T
        similarity[100] = -np.inf
        nearest = np.argsort(similarity)[-20:]
        self.assertTrue(np.all((nearest >= 100) & (nearest < 130)))

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged[:130], np.zeros(130, dtype=int))
        np.testing.assert_array_equal(merged[130:], np.full(22, 2))

    def test_unique_event_is_protected_even_when_both_cosines_are_high(self) -> None:
        """A Binance-like event with original texts survives despite matching a broad topic's vocabulary."""

        features = _features(np.ones((152, 2)), np.ones((152, 2)))
        labels = np.array([0] * 100 + [1] * 30 + [2] * 22)
        texts = ([f"Crypto market report {index}" for index in range(100)]
                 + ["Repeated commentary on the crypto market"] * 30
                 + [f"Binance incident update {index}" for index in range(22)])

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged[:130], np.zeros(130, dtype=int))
        np.testing.assert_array_equal(merged[130:], np.full(22, 2))

    def test_largest_eligible_parent_wins_over_a_closer_small_anchor(self) -> None:
        """A copied family extends the main story instead of creating a second story around a nearer fragment."""

        angles = np.deg2rad([0.0, 30.0, 32.0])
        centers = np.column_stack([np.cos(angles), np.sin(angles)])
        sizes = [100, 27, 27]
        features = _features(np.repeat(centers, sizes, axis=0), np.ones((sum(sizes), 1)))
        labels = np.repeat([0, 1, 2], sizes)
        texts = ([f"Main story report {index}" for index in range(100)]
                 + [f"Related clarification {index}" for index in range(27)] + ["Copied clarification"] * 27)
        self.assertGreater(float(centers[0] @ centers[2]), 0.79)
        self.assertGreater(float(centers[1] @ centers[2]), float(centers[0] @ centers[2]))

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged[:100], np.zeros(100, dtype=int))
        np.testing.assert_array_equal(merged[100:127], np.full(27, 1))
        np.testing.assert_array_equal(merged[127:], np.zeros(27, dtype=int))

    def test_original_anchor_prevents_transitive_centroid_chaining(self) -> None:
        """A-B and B-C similarity cannot pull C into A when original A-C similarity fails the gate."""

        angles = np.deg2rad([0.0, 30.0, 45.0])
        centers = np.column_stack([np.cos(angles), np.sin(angles)])
        sizes = [10, 9, 8]
        features = _features(np.repeat(centers, sizes, axis=0), np.ones((27, 1)))
        labels = np.repeat([0, 1, 2], sizes)
        texts = [f"Parent report {index}" for index in range(10)] + ["Copied B"] * 9 + ["Copied C"] * 8
        self.assertGreater(float(centers[1] @ centers[2]), 0.82)
        self.assertLess(float(centers[0] @ centers[2]), 0.82)

        merged = merge_repeated_story_fragments(labels, features, texts, min_emb=0.82)

        np.testing.assert_array_equal(merged[:19], np.zeros(19, dtype=int))
        np.testing.assert_array_equal(merged[19:], np.full(8, 2))

    def test_unicode_case_and_whitespace_normalization_recognize_copies(self) -> None:
        """Unicode composition, case and spacing do not hide an exact repeated text."""

        features = _features(np.ones((7, 2)), np.ones((7, 1)))
        labels = np.array([0] * 4 + [1] * 3)
        texts = ["Report one", "Report two", "Report three", "Report four",
                 "Café  ORGAN\tDONATION", "CAFE\u0301 organ\ndonation", "café organ donation"]

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged, np.zeros(7, dtype=int))

    def test_empty_texts_never_supply_or_inflate_duplicate_evidence(self) -> None:
        """Blank documents stay in the denominator and never count as repeated observations."""

        features = _features(np.ones((14, 2)), np.ones((14, 1)))
        labels = np.array([0] * 8 + [1] * 6)
        for satellite in (["", " ", "\n", "\t", "", ""],
                          ["Repeated", " REPEATED ", "", " ", "\n", "\t"]):
            with self.subTest(satellite=satellite):
                texts = [f"Original report {index}" for index in range(8)] + satellite
                np.testing.assert_array_equal(merge_repeated_story_fragments(labels, features, texts), labels)

    def test_duplicate_share_gate_includes_its_exact_boundary(self) -> None:
        """Two excess copies among four texts meet a half-copy gate but not a higher threshold."""

        features = _features(np.ones((9, 2)), np.ones((9, 1)))
        labels = np.array([0] * 5 + [1] * 4)
        texts = [f"Original report {index}" for index in range(5)] + ["Repeated"] * 3 + ["Unique"]

        boundary = merge_repeated_story_fragments(labels, features, texts)
        above = merge_repeated_story_fragments(labels, features, texts, min_duplicate_share=0.500001)

        np.testing.assert_array_equal(boundary, np.zeros(9, dtype=int))
        np.testing.assert_array_equal(above, labels)

    def test_semantic_and_lexical_evidence_are_both_required(self) -> None:
        """Shared words cannot replace semantic agreement, and shared embeddings cannot replace lexical evidence."""

        labels = np.array([0, 0, 0, 1, 1])
        texts = ["Parent one", "Parent two", "Parent three", "Copied", "Copied"]
        for embeddings, terms in (
            (np.ones((5, 2)), np.array([[1.0, 0.0]] * 3 + [[0.0, 1.0]] * 2)),
            (np.array([[1.0, 0.0]] * 3 + [[0.0, 1.0]] * 2), np.ones((5, 1))),
            (np.zeros((5, 2)), np.ones((5, 1))),
            (np.ones((5, 2)), np.zeros((5, 0))),
        ):
            with self.subTest(embeddings=embeddings.tolist()), np.errstate(all="raise"):
                features = _features(embeddings, terms)
                np.testing.assert_array_equal(merge_repeated_story_fragments(labels, features, texts), labels)

    def test_outliers_original_arrays_and_document_counts_are_preserved(self) -> None:
        """Consolidation changes only a copied label array, retaining every member and negative outlier."""

        features = _features(np.ones((7, 2)), np.ones((7, 1)))
        labels = np.array([-1, -2, 7, 7, 7, 3, 3])
        texts = ["Outlier one", "Outlier two", "Report one", "Report two", "Report three", "Copy", "COPY"]
        original_labels = labels.copy()
        original_embeddings = features.emb_centered.copy()
        original_terms = features.tfidf.copy()

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged, [-1, -2, 7, 7, 7, 7, 7])
        self.assertFalse(np.shares_memory(merged, labels))
        np.testing.assert_array_equal(labels, original_labels)
        np.testing.assert_array_equal(features.emb_centered, original_embeddings)
        self.assertEqual((features.tfidf != original_terms).nnz, 0)

    def test_empty_all_outlier_and_single_cluster_inputs_are_safe(self) -> None:
        """Inputs without two assigned clusters return detached labels without creating assignments."""

        for labels in (np.array([], dtype=int), np.array([-1, -2]), np.array([4, 4, -1])):
            with self.subTest(labels=labels.tolist()):
                features = _features(np.ones((len(labels), 2)), np.ones((len(labels), 1)))
                merged = merge_repeated_story_fragments(labels, features, ["Copy"] * len(labels))
                np.testing.assert_array_equal(merged, labels)
                self.assertIsNot(merged, labels)

    def test_equal_size_anchors_have_a_deterministic_label_tiebreak(self) -> None:
        """Equivalent original anchors resolve a copied satellite using the smaller original label."""

        features = _features(np.ones((8, 2)), np.ones((8, 1)))
        labels = np.array([9, 9, 9, 4, 4, 4, 8, 8])
        texts = [f"Unique report {index}" for index in range(6)] + ["Copy", "COPY"]

        merged = merge_repeated_story_fragments(labels, features, texts)

        np.testing.assert_array_equal(merged, [9, 9, 9, 4, 4, 4, 4, 4])

    def test_invalid_cutoffs_and_mismatched_rows_fail_explicitly(self) -> None:
        """Invalid configuration and inconsistent feature/text ordering cannot silently merge data."""

        features = _features(np.ones((2, 2)), np.ones((2, 1)))
        for overrides in ({"min_emb": -0.1}, {"min_emb": float("nan")}, {"min_lex": float("inf")},
                          {"min_duplicate_share": 0.0}, {"min_duplicate_share": 1.1},
                          {"min_duplicate_share": float("nan")}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                merge_repeated_story_fragments([0, 1], features, ["one", "two"], **overrides)
        for labels, texts in (([0, 1], ["one"]), ([0], ["one"]), ([[0, 1]], ["one"])):
            with self.subTest(labels=labels, texts=texts), self.assertRaises(ValueError):
                merge_repeated_story_fragments(labels, features, texts)


if __name__ == "__main__":
    unittest.main()
