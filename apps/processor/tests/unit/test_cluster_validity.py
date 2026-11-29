"""Silhouette and DBCV counters of CLUSTER_DOCUMENTS (plan v0.8 section 3.3)."""

from __future__ import annotations

import unittest

import numpy as np
from trend_processor.processing.clustering import cluster_validity


def blobs(groups: int, per_group: int, spread: float, seed: int = 0) -> tuple[np.ndarray, np.ndarray, list[int]]:
    """Return unit vectors and 2-D points of well-separated groups, with their labels."""

    rng = np.random.default_rng(seed)
    centres = np.eye(8)[:groups] * 5
    points = np.concatenate([centre + rng.normal(scale=spread, size=(per_group, 8)) for centre in centres])
    embeddings = points / np.linalg.norm(points, axis=1, keepdims=True)
    reduced = np.concatenate([np.full((per_group, 2), index * 10.0) + rng.normal(scale=spread, size=(per_group, 2))
                              for index in range(groups)])
    labels = [index for index in range(groups) for _ in range(per_group)]
    return embeddings.astype(np.float32), reduced.astype(np.float32), labels


class ClusterValidityTests(unittest.TestCase):
    """Scores are integers scaled by 1000, reproducible, and skipped when undefined."""

    def test_separated_groups_score_high(self) -> None:
        """Tight, distant groups give silhouettes and DBCV close to 1."""

        embeddings, reduced, labels = blobs(3, 40, 0.2)
        scores = cluster_validity(reduced, embeddings, labels, seed=42)
        self.assertEqual(scores["validity_points"], 120)
        self.assertGreater(scores["silhouette_milli"], 800)
        self.assertGreater(scores["silhouette_reduced_milli"], 800)
        self.assertGreater(scores["dbcv_milli"], 500)
        self.assertEqual(scores, cluster_validity(reduced, embeddings, labels, seed=42))

    def test_mixed_labels_score_lower(self) -> None:
        """Shuffled labels on the same points score far below the true partition."""

        embeddings, reduced, labels = blobs(3, 40, 0.2)
        shuffled = list(np.random.default_rng(1).permutation(labels))
        self.assertLess(cluster_validity(reduced, embeddings, shuffled, seed=42)["silhouette_milli"],
                        cluster_validity(reduced, embeddings, labels, seed=42)["silhouette_milli"] - 500)

    def test_outliers_count_against_dbcv_only(self) -> None:
        """Outliers are left out of the silhouette but stay in the DBCV sample."""

        embeddings, reduced, labels = blobs(3, 40, 0.2)
        noisy = [-1 if index % 4 == 0 else label for index, label in enumerate(labels)]
        scores = cluster_validity(reduced, embeddings, noisy, seed=42)
        self.assertEqual(scores["validity_points"], 120)
        self.assertIn("silhouette_milli", scores)
        self.assertLess(scores["dbcv_milli"], cluster_validity(reduced, embeddings, labels, seed=42)["dbcv_milli"])

    def test_sample_cap_and_degenerate_partitions(self) -> None:
        """The sample is capped; one cluster or only outliers give no scores."""

        embeddings, reduced, labels = blobs(2, 60, 0.2)
        self.assertEqual(cluster_validity(reduced, embeddings, labels, seed=7, max_points=50)["validity_points"], 50)
        self.assertEqual(cluster_validity(reduced, embeddings, [0] * len(labels), seed=7), {})
        self.assertEqual(cluster_validity(reduced, embeddings, [-1] * len(labels), seed=7), {})


if __name__ == "__main__":
    unittest.main()
