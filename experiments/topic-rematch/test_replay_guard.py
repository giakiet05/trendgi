"""Unit tests of the item-level MATCH replay (`replay_guard.py`), on synthetic runs without MongoDB.

    cd apps/processor && uv run --frozen python -m unittest discover -s ../../experiments/topic-rematch -t ../../experiments/topic-rematch
"""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ground-truth"))

from replay_guard import GuardSetting, orphaned_trends, replay  # noqa: E402
from trend_processor.rematch import StoredCluster, StoredRun  # noqa: E402

T = datetime(2026, 11, 3, 17, tzinfo=timezone.utc)
TRAFFIC, PLANE = np.array([1, 0, 0, 0], dtype=np.float32), np.array([0, 1, 0, 0], dtype=np.float32)


def cluster(label: int, prefix_counts: dict[str, int], centroid: np.ndarray) -> StoredCluster:
    """Build a stored cluster whose members are `<prefix><n>` items."""

    rows = tuple({"content_item_id": f"{prefix}{n}"} for prefix, count in prefix_counts.items() for n in range(count))
    return StoredCluster(label, centroid, rows)


def runs() -> list[StoredRun]:
    """Two runs: traffic and plane apart, then one cluster where traffic swallows plane (0.18 of it)."""

    first = StoredRun("01a00000-0000-7000-8000-000000000001", T, 720,
                      (cluster(0, {"t": 90}, TRAFFIC), cluster(1, {"p": 20}, PLANE)))
    mixed = (3 * TRAFFIC + PLANE) / np.linalg.norm(3 * TRAFFIC + PLANE)
    second = StoredRun("01a00000-0000-7000-8000-000000000002", T + timedelta(hours=6), 720,
                       (cluster(0, {"t": 90, "p": 20}, mixed),))
    return [first, second]


BASE = GuardSetting("baseline", min_overlap=0.2, join_min_overlap=0.5, join_min_cos=0.4, guard_min_items=30, guard_min_share=0.3)


class ReplayGuardTests(unittest.TestCase):
    """The replay applies the pipeline's guard, with the trend rule fed by open trends per run."""

    def test_container_takes_the_event_without_the_trend_rule(self) -> None:
        """Baseline: the plane topic gets no item in the second run, so its open trend is orphaned."""

        stored = runs()
        first_assigned = replay(stored[:1], BASE, {})[stored[0].run_id]
        plane_topic = first_assigned["p0"]
        trending = {stored[0].run_id: set(), stored[1].run_id: {plane_topic}}
        assigned = replay(stored, BASE, trending)
        self.assertNotIn(plane_topic, set(assigned[stored[1].run_id].values()))
        self.assertEqual(orphaned_trends(stored, trending, assigned)["orphan_runs"], 1)

    def test_trend_rule_keeps_the_trending_topic(self) -> None:
        """With the trend rule the plane items go back to their topic and the trend keeps its posts."""

        stored = runs()
        plane_topic = replay(stored[:1], BASE, {})[stored[0].run_id]["p0"]
        trending = {stored[0].run_id: set(), stored[1].run_id: {plane_topic}}
        setting = replace(BASE, name="C", trend_min_items=10)
        assigned = replay(stored, setting, trending)[stored[1].run_id]
        self.assertEqual({assigned[f"p{n}"] for n in range(20)}, {plane_topic})
        self.assertEqual(len({assigned[f"t{n}"] for n in range(90)}), 1)
        self.assertEqual(orphaned_trends(stored, trending, {stored[0].run_id: {}, stored[1].run_id: assigned})["orphan_runs"], 0)


if __name__ == "__main__":
    unittest.main()
