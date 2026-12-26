"""Tests of the measurements, on labels small enough to check by hand."""

import unittest

import numpy as np
from measures import (
    best_branch,
    best_group,
    checks_met,
    event_scores,
    fate,
    own_cluster,
    spread,
)


def mask(size: int, *indices: int) -> np.ndarray:
    """Return a boolean mask with the given positions set."""

    result = np.zeros(size, dtype=bool)
    result[list(indices)] = True
    return result


class OwnClusterTest(unittest.TestCase):
    """An event needs half of its posts in one cluster that is 60% about it."""

    def test_clean_cluster(self):
        labels = np.array([0, 0, 0, 1, 1, -1])
        found, coverage, purity = own_cluster(labels, mask(6, 0, 1, 2, 5), np.ones(6, dtype=bool))
        self.assertTrue(found)
        self.assertEqual((coverage, purity), (0.75, 1.0))

    def test_swallowed_event(self):
        labels = np.zeros(10, dtype=int)
        self.assertFalse(own_cluster(labels, mask(10, 0, 1, 2), np.ones(10, dtype=bool))[0])

    def test_unknown_posts_do_not_count(self):
        labels = np.zeros(5, dtype=int)
        self.assertTrue(own_cluster(labels, mask(5, 0, 1), mask(5, 0, 1))[0])

    def test_no_cluster(self):
        self.assertEqual(own_cluster(np.full(3, -1), mask(3, 0), np.ones(3, dtype=bool)), (False, 0.0, 0.0))


class FateTest(unittest.TestCase):
    """The four outcomes exclude each other."""

    def test_every_outcome(self):
        old = mask(12, 0, 1, 2, 3)
        self.assertEqual(fate(old, np.array([5, 5, 5, -1] + [0] * 8)), "kept")
        self.assertEqual(fate(old, np.array([0, 0, 0, 0] + [0] * 8)), "glued")
        self.assertEqual(fate(old, np.array([1, 2, -1, -1] + [0] * 8)), "split")
        self.assertEqual(fate(old, np.array([1, -1, -1, -1] + [0] * 8)), "dissolved")
        self.assertEqual(fate(old, np.full(12, -1)), "dissolved")


class EventScoresTest(unittest.TestCase):
    """Only clusters that are 60% about the event count for it."""

    def test_two_windows(self):
        known = np.ones(4, dtype=bool)
        good = (np.array([0, 0, 1, 1]), mask(4, 0, 1), known)
        lost = (np.array([0, 0, 0, 0]), mask(4, 0, 1), known)
        self.assertEqual(event_scores([good, lost]), (0.5, 1.0, 1.0))
        self.assertEqual(event_scores([(np.full(4, -1), mask(4, 0), known)]), (0.0, 0.0, 0.0))

    def test_checks(self):
        limits = {"coverage_min": 0.6, "purity_min": 0.7, "fragments_max": 2}
        self.assertEqual(checks_met((0.5, 1.0, 1.0), limits), 2)
        self.assertEqual(checks_met((0.0, 0.0, 0.0), limits), 0)


class BranchTest(unittest.TestCase):
    """A story is separable when some branch holds half of it and is 90% about it."""

    def test_branch_found(self):
        # Leaves 0-1 merge into 4, leaves 2-3 into 5, then everything into 6.
        tree = np.array([[0, 1], [2, 3], [4, 5]])
        result = best_branch(tree, mask(4, 0, 1), min_size=2)
        self.assertEqual(result, {"separable": True, "size": 2, "purity": 1.0, "coverage": 1.0})

    def test_mixed_from_the_start(self):
        tree = np.array([[0, 2], [1, 3], [4, 5]])
        self.assertFalse(best_branch(tree, mask(4, 0, 1), min_size=2)["separable"])

    def test_size_limit(self):
        self.assertFalse(best_group(np.array([2, 4]), np.array([2, 2]), 2, min_size=3)["separable"])
        self.assertEqual(best_group(np.array([2]), np.array([2]), 2, min_size=3)["size"], 0)


class SpreadTest(unittest.TestCase):
    """Summary over seeds."""

    def test_values(self):
        self.assertEqual(spread([1, 2, 3]), {"mean": 2.0, "sd": 1.0, "min": 1.0, "max": 3.0})


if __name__ == "__main__":
    unittest.main()
