"""Unit tests of the pure helpers of the two-stage experiment (no Spark, UMAP or MongoDB).

    python -m unittest test_twostage -v      # inside the processor image, see run.sh
"""

from __future__ import annotations

import unittest

import numpy as np

from evaluate import case_scores
from stage1_spark import micro_counts, partition_keys
from twostage import block_majority, copy_rows, drop_small_clusters, map_back, normalize_rows, stratified_sample


class PartitionTest(unittest.TestCase):
    """Partition keys and the split of k over partitions."""

    def test_day_keys_follow_base_rows_for_copies(self) -> None:
        """A synthetic copy lands in the partition of its original's day."""

        days = np.array([100, 101, 101, 103])
        keys = partition_keys(days, 8, "day", seed=1)
        self.assertEqual(keys.tolist(), [0, 1, 1, 2, 0, 1, 1, 2])

    def test_random_keys_use_as_many_partitions_as_days(self) -> None:
        """Random mode draws keys in 0..days-1 and is reproducible."""

        days = np.array([5, 6, 7] * 10)
        keys = partition_keys(days, 300, "random", seed=3)
        self.assertEqual(set(keys.tolist()), {0, 1, 2})
        self.assertEqual(keys.tolist(), partition_keys(days, 300, "random", seed=3).tolist())

    def test_unknown_mode_fails(self) -> None:
        """An unknown partition mode is an error, not a silent default."""

        with self.assertRaises(ValueError):
            partition_keys(np.array([1]), 1, "source", seed=0)

    def test_micro_counts_are_proportional_and_bounded(self) -> None:
        """Each partition gets its share of k, at least one and at most its documents."""

        counts = micro_counts(np.array([1000, 3000, 2]), 400)
        self.assertEqual(counts.tolist(), [100, 300, 1])
        self.assertEqual(micro_counts(np.array([5, 5]), 100).tolist(), [5, 5])


class Stage2HelpersTest(unittest.TestCase):
    """Weighting helpers and mapping back to documents."""

    def test_block_majority_takes_mode_per_block(self) -> None:
        """Repeated centroids collapse to their most common label, ties to the smallest."""

        labels = np.array([0, 0, 1, -1, 2, 2, 2, 5, -1])
        self.assertEqual(block_majority(labels, np.array([3, 1, 3, 2])).tolist(), [0, -1, 2, -1])

    def test_drop_small_clusters_counts_documents(self) -> None:
        """A cluster of micro-clusters survives only with enough documents, then labels are renumbered."""

        labels = np.array([0, 0, 1, 1, 2, -1])
        sizes = np.array([60, 50, 10, 20, 150, 500])
        self.assertEqual(drop_small_clusters(labels, sizes, 100).tolist(), [0, 0, -1, -1, 1, -1])

    def test_map_back_turns_noise_micro_clusters_into_outliers(self) -> None:
        """Documents take their micro-cluster's label; noise micro-clusters give outliers."""

        self.assertEqual(map_back(np.array([2, 0, 1, 2]), np.array([-1, 4, 7])).tolist(), [7, -1, 4, 7])

    def test_normalize_rows_keeps_zero_rows(self) -> None:
        """Rows become unit length; a zero row stays zero instead of NaN."""

        out = normalize_rows(np.array([[3.0, 4.0], [0.0, 0.0]]))
        np.testing.assert_allclose(out, [[0.6, 0.8], [0.0, 0.0]], rtol=1e-6)


class DataHelpersTest(unittest.TestCase):
    """Synthetic copies and the stratified sample."""

    def test_copy_rows_is_deterministic_and_close(self) -> None:
        """Copy 0 is the base row; later copies are unit vectors near it and identical across calls."""

        base = normalize_rows(np.random.default_rng(0).normal(size=(4, 1024)))
        rows = copy_rows(base, np.array([1, 5, 9]))
        np.testing.assert_array_equal(rows[0], base[1])
        np.testing.assert_allclose(np.linalg.norm(rows, axis=1), 1.0, rtol=1e-5)
        self.assertGreater(float(rows[1] @ base[1]), 0.99)
        np.testing.assert_array_equal(rows, copy_rows(base, np.array([1, 5, 9])))

    def test_stratified_sample_covers_every_stratum(self) -> None:
        """Every stratum is sampled at the fraction, at least one row each."""

        keys = ["a"] * 10 + ["b"] * 20 + ["c"]
        sample = stratified_sample(keys, 0.3, seed=7)
        drawn = [keys[index] for index in sample]
        self.assertEqual((drawn.count("a"), drawn.count("b"), drawn.count("c")), (3, 6, 1))


class CaseScoresTest(unittest.TestCase):
    """ECCO and Learjet case description."""

    def test_own_cluster_needs_coverage_and_purity(self) -> None:
        """An event owns a cluster when most of it is there and it is most of the cluster."""

        labels = np.array([3, 3, 3, -1, 4, 4])
        members = np.array([True, True, False, True, False, False])
        result = case_scores(labels, members, None)
        self.assertEqual((result["main_cluster"], result["coverage"], result["purity"]), (3, 0.667, 0.667))
        self.assertTrue(result["own_cluster"])

    def test_all_outliers_has_no_cluster(self) -> None:
        """An event left entirely as outliers has no main cluster."""

        result = case_scores(np.array([-1, -1, 2]), np.array([True, True, False]), None)
        self.assertIsNone(result["main_cluster"])
        self.assertFalse(result["own_cluster"])


if __name__ == "__main__":
    unittest.main()
