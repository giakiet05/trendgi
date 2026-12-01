"""Unit tests of the daily clustering experiment.

    ./run.sh 3g -m unittest test_daily -v      # inside the processor image (UMAP and HDBSCAN for stage A)
"""

from __future__ import annotations

import unittest

import numpy as np

from daily import (assign_noise, center, centroids_of, day_groups, document_topics, link_components, link_hdbscan, renumber, stage_a,
                   too_small)


def unit(rows: np.ndarray) -> np.ndarray:
    """Normalize rows to unit length."""

    return (rows / np.linalg.norm(rows, axis=1, keepdims=True)).astype(np.float32)


def blobs(centers: np.ndarray, count: int, spread: float, rng: np.random.Generator) -> np.ndarray:
    """Draw `count` unit vectors around each center."""

    return unit(np.concatenate([center + rng.normal(0, spread, (count, centers.shape[1])) for center in centers]))


class HelperTest(unittest.TestCase):
    """Grouping, centroids and renumbering."""

    def test_day_groups(self) -> None:
        """Rows are grouped by day in ascending day order."""

        groups = day_groups(np.array([3, 1, 3, 2]))
        self.assertEqual(list(groups), [1, 2, 3])
        self.assertEqual(groups[3].tolist(), [0, 2])

    def test_too_small_uses_umap_floor(self) -> None:
        """A day needs at least the cluster size and the UMAP neighbor floor."""

        self.assertTrue(too_small(10, 5))
        self.assertFalse(too_small(11, 5))
        self.assertTrue(too_small(20, 30))

    def test_centroids_ignore_outliers(self) -> None:
        """Centroids are unit means of their rows; outliers do not count."""

        embeddings = unit(np.array([[1, 0], [1, 0.0001], [0, 1], [-1, 0]], dtype=float))
        centroids, sizes = centroids_of(embeddings, np.array([0, 0, 1, -1]), 2)
        self.assertEqual(sizes.tolist(), [2, 1])
        np.testing.assert_allclose(np.linalg.norm(centroids, axis=1), [1, 1], rtol=1e-5)
        np.testing.assert_allclose(centroids[1], [0, 1], atol=1e-6)

    def test_center_removes_shared_direction(self) -> None:
        """Vectors sharing one big direction become nearly orthogonal after centering."""

        shared = np.zeros(8)
        shared[0] = 10
        rows = unit(shared + np.eye(8)[1:5])
        self.assertGreater(float(rows[0] @ rows[1]), 0.98)
        centered = center(rows)
        np.testing.assert_allclose(np.linalg.norm(centered, axis=1), 1, rtol=1e-5)
        self.assertLess(float(centered[0] @ centered[1]), 0)

    def test_renumber_keeps_outliers(self) -> None:
        """Labels are renumbered by first appearance and -1 stays."""

        self.assertEqual(renumber(np.array([7, -1, 3, 7])).tolist(), [0, -1, 1, 0])


class LinkTest(unittest.TestCase):
    """Stage B linking and noise assignment."""

    def test_components_chain_above_threshold(self) -> None:
        """Clusters linked through a chain of cosine >= t share a topic; a far one stays alone."""

        angles = np.radians([0, 20, 40, 120])
        centroids = unit(np.stack([np.cos(angles), np.sin(angles)], axis=1))
        # cos 20 deg = 0.94: neighbors link, 0 and 40 deg (0.77) link only through 20 deg.
        self.assertEqual(link_components(centroids, 0.9).tolist(), [0, 0, 0, 1])
        self.assertEqual(link_components(centroids, 0.95).tolist(), [0, 1, 2, 3])

    def test_components_empty(self) -> None:
        """No daily clusters gives no topics."""

        self.assertEqual(len(link_components(np.zeros((0, 4), dtype=np.float32), 0.9)), 0)

    def test_document_topics(self) -> None:
        """Documents take their daily cluster's topic; outliers stay -1."""

        self.assertEqual(document_topics(np.array([1, -1, 0, 2]), np.array([5, 5, 6])).tolist(), [5, -1, 5, 6])

    def test_assign_noise_respects_threshold(self) -> None:
        """An outlier joins the nearest topic only above the threshold."""

        embeddings = unit(np.array([[1, 0], [0, 1], [0.95, 0.31], [-1, 0.01]], dtype=float))
        labels, count = assign_noise(embeddings, np.array([0, 1, -1, -1]), 0.9)
        self.assertEqual(labels.tolist(), [0, 1, 0, -1])
        self.assertEqual(count, 1)

    def test_assign_noise_without_topics(self) -> None:
        """All-outlier input is returned unchanged."""

        labels, count = assign_noise(unit(np.ones((3, 2))), np.array([-1, -1, -1]), 0.5)
        self.assertEqual(labels.tolist(), [-1, -1, -1])
        self.assertEqual(count, 0)

    def test_hdbscan_link_keeps_noise_as_own_topics(self) -> None:
        """Every daily cluster gets a topic; similar centroids share one."""

        rng = np.random.default_rng(0)
        centers = unit(rng.normal(size=(3, 32)))
        centroids = blobs(centers, 12, 0.05, rng)
        stray = unit(rng.normal(size=(1, 32)))
        topics, facts = link_hdbscan(np.concatenate([centroids, stray]), np.full(37, 50), seed=1)
        self.assertTrue((topics >= 0).all())
        self.assertEqual(facts["min_cluster_size"], 2)
        for group in range(3):
            self.assertEqual(len(set(topics[group * 12:(group + 1) * 12].tolist())), 1)


class StageATest(unittest.TestCase):
    """Stage A on synthetic days."""

    def test_one_day_burst_gets_its_own_daily_cluster(self) -> None:
        """A small burst on one day forms a daily cluster; a tiny day is skipped."""

        rng = np.random.default_rng(1)
        centers = unit(rng.normal(size=(3, 32)))
        day_one = blobs(centers[:2], 80, 0.05, rng)
        burst = blobs(centers[2:], 20, 0.03, rng)
        tiny = blobs(centers[:1], 5, 0.05, rng)
        embeddings = np.concatenate([day_one, burst, tiny])
        days = np.array([1] * 180 + [2] * 5)
        assignment, centroids, sizes, cluster_days, facts = stage_a(embeddings, days, seed=1, min_cluster_size=15)
        self.assertEqual(len(set(assignment[160:180].tolist()) - {-1}), 1)
        self.assertTrue((assignment[180:] == -1).all())
        self.assertTrue(facts[1]["skipped"])
        self.assertEqual(len(centroids), len(sizes))
        self.assertTrue((cluster_days == 1).all())


if __name__ == "__main__":
    unittest.main()
