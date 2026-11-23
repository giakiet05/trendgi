"""In-memory replay of MATCH_TOPICS over stored clusters (`lab rematch`)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.processing.matching import new_topic_id
from trend_processor.rematch import (
    RematchSetting,
    StoredCluster,
    StoredRun,
    assignment_rows,
    rematch,
)

T = datetime(2026, 10, 21, tzinfo=timezone.utc)
GOLD, STORM = np.array([1, 0], dtype=np.float32), np.array([0, 1], dtype=np.float32)


def cluster(label: int, centroid: np.ndarray, prefix: str, count: int, start: int = 0) -> StoredCluster:
    """Return a stored cluster whose members are content items `prefix<n>`."""

    rows = tuple({"document_id": f"d-{prefix}{n}", "content_item_id": f"{prefix}{n}", "source": "news", "published_at": T}
                 for n in range(start, start + count))
    return StoredCluster(label, centroid, rows)


def run(index: int, *clusters: StoredCluster, max_age: int = 720) -> StoredRun:
    """Return run `index` of a 6-hourly series."""

    return StoredRun(f"run-{index}", T + timedelta(hours=6 * index), max_age, clusters)


class RematchTests(unittest.TestCase):
    """Replaying the matcher reproduces MATCH_TOPICS decisions per mode."""

    def test_modes_disagree_when_centroids_mislead(self) -> None:
        """With swapped centroids, centroid mode swaps the topics while shared_items follows the items."""

        series = [run(0, cluster(0, GOLD, "g", 10), cluster(1, STORM, "s", 10)),
                  run(1, cluster(0, GOLD, "s", 10), cluster(1, STORM, "g", 10))]
        gold, storm = new_topic_id("run-0", 0), new_topic_id("run-0", 1)
        shared = rematch(series, RematchSetting("shared_items", min_overlap=0.3))
        self.assertEqual(shared["run-1"], {0: storm, 1: gold})
        centroid = rematch(series, RematchSetting("centroid", threshold=0.75))
        self.assertEqual(centroid["run-1"], {0: gold, 1: storm})

    def test_candidates_expire_with_item_age(self) -> None:
        """A topic not seen within the item-age limit is no longer a candidate."""

        series = [run(0, cluster(0, GOLD, "g", 10), max_age=6), run(2, cluster(0, GOLD, "g", 10), max_age=6)]
        assigned = rematch(series, RematchSetting("shared_items"))
        self.assertEqual(assigned["run-2"][0], new_topic_id("run-2", 0))

    def test_assignment_rows_and_unknown_mode(self) -> None:
        """Rows carry the replayed topic ID; an unknown mode is rejected."""

        series = [run(0, cluster(0, GOLD, "g", 2))]
        rows = assignment_rows(series, rematch(series, RematchSetting("centroid")))
        self.assertEqual([row["topic_id"] for row in rows["run-0"]], [new_topic_id("run-0", 0)] * 2)
        self.assertEqual(RematchSetting("shared_items", min_overlap=0.2).name, "shared_items:min_overlap=0.2")
        with self.assertRaises(ValueError):
            rematch(series, RematchSetting("nearest"))


if __name__ == "__main__":
    unittest.main()
