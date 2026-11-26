"""Sticky topic membership replay (`lab rematch --sticky`, plan v0.7 section 3.9)."""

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
    topic_metrics,
)
from trend_processor.sticky import (
    GuardSetting,
    StickySetting,
    guard_setting,
    guarded_replay,
    item_fates,
    merge_events,
    row_topic_metrics,
    sticky_replay,
)

T = datetime(2026, 10, 21, tzinfo=timezone.utc)
LABOUR, LAOS, OTHER = (np.array(vector, dtype=np.float32) for vector in ([1, 0, 0], [0, 1, 0], [0, 0, 1]))


def rows(prefix: str, start: int, count: int) -> tuple[dict, ...]:
    """Return member rows for content items `prefix<n>`."""

    return tuple({"document_id": f"d-{prefix}{n}", "content_item_id": f"{prefix}{n}", "source": "news", "published_at": T}
                 for n in range(start, start + count))


def cluster(label: int, centroid: np.ndarray, *parts: tuple[dict, ...]) -> StoredCluster:
    """Return a stored cluster made of the given row groups."""

    return StoredCluster(label, centroid, tuple(row for part in parts for row in part))


def run(index: int, *clusters: StoredCluster, max_age: int = 720) -> StoredRun:
    """Return run `index` of a 6-hourly series."""

    return StoredRun(f"run-{index}", T + timedelta(hours=6 * index), max_age, clusters)


def topics_of(result_rows: list[dict]) -> dict[str, str]:
    """Map content item ID to topic ID."""

    return {row["content_item_id"]: row["topic_id"] for row in result_rows}


class StickyReplayTests(unittest.TestCase):
    """Items keep their first topic; only items without a topic follow their cluster."""

    def setUp(self) -> None:
        """Two topics, then one cluster holding both plus new items (the ECCO and Laos case)."""

        self.series = [
            run(0, cluster(0, LABOUR, rows("w", 0, 30)), cluster(1, LAOS, rows("l", 0, 20))),
            run(1, cluster(0, LABOUR, rows("w", 0, 30), rows("l", 0, 20), rows("n", 0, 5))),
        ]
        self.labour, self.laos = new_topic_id("run-0", 0), new_topic_id("run-0", 1)

    def test_merged_cluster_keeps_both_topics(self) -> None:
        """Old items stay put; new items join the topic owning most of the cluster."""

        result = sticky_replay(self.series, StickySetting(0.5))
        owner = topics_of(result.rows["run-1"])
        self.assertEqual({owner[f"w{n}"] for n in range(30)}, {self.labour})
        self.assertEqual({owner[f"l{n}"] for n in range(20)}, {self.laos})
        self.assertEqual({owner[f"n{n}"] for n in range(5)}, {self.labour})
        self.assertEqual(result.contested_clusters["run-1"], 1)
        self.assertEqual(result.new_items_joined["run-1"], 5)

    def test_pipeline_matching_drops_the_smaller_topic(self) -> None:
        """Baseline: the one-to-one matcher gives the whole cluster to the larger topic."""

        assigned = rematch(self.series, RematchSetting("shared_items", min_overlap=0.2))
        owner = topics_of(assignment_rows(self.series, assigned)["run-1"])
        self.assertEqual(set(owner.values()), {self.labour})

    def test_weak_majority_starts_a_new_topic(self) -> None:
        """New items do not join a topic owning less than `join_min` of the cluster."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 10))),
                  run(1, cluster(0, OTHER, rows("w", 0, 3), rows("n", 0, 17)))]
        result = sticky_replay(series, StickySetting(0.5))
        owner = topics_of(result.rows["run-1"])
        self.assertEqual({owner[f"w{n}"] for n in range(3)}, {new_topic_id("run-0", 0)})
        self.assertEqual({owner[f"n{n}"] for n in range(17)}, {new_topic_id("run-1", 0)})
        self.assertEqual(result.new_topics["run-1"], 1)

    def test_expired_topic_releases_its_items(self) -> None:
        """An item whose topic left the item-age window is treated as new."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 10)), max_age=6),
                  run(2, cluster(0, LABOUR, rows("w", 0, 10)), max_age=6)]
        owner = topics_of(sticky_replay(series, StickySetting(0.5)).rows["run-2"])
        self.assertEqual(set(owner.values()), {new_topic_id("run-2", 0)})

    def test_outliers_stay_members_only_when_asked(self) -> None:
        """An assigned item marked as outlier stays in its topic with `keep_outliers`."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 10))), run(1, cluster(0, LABOUR, rows("w", 0, 8)))]
        outliers = {"run-1": rows("w", 8, 2) + rows("x", 0, 1)}
        kept = sticky_replay(series, StickySetting(0.5), outliers).rows["run-1"]
        dropped = sticky_replay(series, StickySetting(0.5, keep_outliers=False), outliers).rows["run-1"]
        self.assertEqual(len(kept), 10)
        self.assertNotIn("x0", topics_of(kept))
        self.assertEqual(len(dropped), 8)

    def test_join_min_is_validated(self) -> None:
        """A share outside (0, 1] is rejected."""

        with self.assertRaises(ValueError):
            StickySetting(0)


class GuardReplayTests(unittest.TestCase):
    """The merge guard splits only clusters that merge live topics."""

    def test_merged_cluster_is_split_back(self) -> None:
        """Both topics keep their items; new items follow the topic the matcher chose."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 30)), cluster(1, LAOS, rows("l", 0, 25))),
                  run(1, cluster(0, LABOUR, rows("w", 0, 30), rows("l", 0, 25), rows("n", 0, 5)))]
        result = guarded_replay(series, GuardSetting(guard_items=20, guard_share=0.2))
        owner = topics_of(result.rows["run-1"])
        labour, laos = new_topic_id("run-0", 0), new_topic_id("run-0", 1)
        self.assertEqual({owner[f"l{n}"] for n in range(25)}, {laos})
        self.assertEqual({owner[f"w{n}"] for n in range(30)} | {owner[f"n{n}"] for n in range(5)}, {labour})
        self.assertEqual((result.guarded_clusters["run-1"], result.kept_topics["run-1"]), (1, 1))

    def test_guard_entries_parse_with_optional_join(self) -> None:
        """`--guards` accepts items:share over the deploy join, or items:share:join:join_cos over another one."""

        self.assertEqual(guard_setting("30:0.3", "recent"), GuardSetting(guard_items=30, guard_share=0.3, owner="recent"))
        custom = guard_setting("30:0.3:0.5:0.4", "recent")
        self.assertEqual((custom.join_overlap, custom.join_cos), (0.5, 0.4))
        self.assertEqual(custom.name, "guard:items=30,share=0.3,join=0.5,join_cos=0.4,owner=recent")
        self.assertEqual(guard_setting("30:0.3").name, "guard:items=30,share=0.3")
        with self.assertRaises(ValueError):
            guard_setting("30:0.3:0.5")

    def test_small_share_is_not_a_merge(self) -> None:
        """Below the guard thresholds the cluster follows the matcher, as in the pipeline."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 30)), cluster(1, LAOS, rows("l", 0, 25))),
                  run(1, cluster(0, LABOUR, rows("w", 0, 30), rows("l", 0, 5)))]
        result = guarded_replay(series, GuardSetting(guard_items=20, guard_share=0.2))
        self.assertEqual(set(topics_of(result.rows["run-1"]).values()), {new_topic_id("run-0", 0)})
        self.assertEqual(result.guarded_clusters["run-1"], 0)


class StickyMetricsTests(unittest.TestCase):
    """Merge detection, per-document topic metrics and item tracing."""

    def test_merge_events_find_the_merging_cluster(self) -> None:
        """A cluster with at least `min_items` from two previous topics is one merge event."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 30)), cluster(1, LAOS, rows("l", 0, 25))),
                  run(1, cluster(0, LABOUR, rows("w", 0, 30), rows("l", 0, 25)))]
        events = merge_events(series, assignment_rows(series, rematch(series, RematchSetting("shared_items", min_overlap=0.2))))
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["topics"], events[0]["swallowed"]), (2, 1))
        guarded = merge_events(series, guarded_replay(series, GuardSetting(guard_items=20, guard_share=0.2)).rows)
        self.assertEqual((guarded[0]["topics"], guarded[0]["swallowed"]), (2, 0))

    def test_row_metrics_equal_cluster_metrics_without_splits(self) -> None:
        """When whole clusters go to one topic, per-document metrics equal the cluster-based ones."""

        series = [run(0, cluster(0, LABOUR, rows("w", 0, 10)), cluster(1, LAOS, rows("l", 0, 10))),
                  run(1, cluster(0, LABOUR, rows("w", 0, 10)), cluster(1, OTHER, rows("o", 0, 10)))]
        assigned = rematch(series, RematchSetting("shared_items", min_overlap=0.2))
        self.assertEqual(row_topic_metrics(series, assignment_rows(series, assigned)), topic_metrics(series, assigned))

    def test_item_fates_count_topics_per_run(self) -> None:
        """Tracing reports how many followed items each topic holds per run."""

        series = [run(0, cluster(0, LABOUR, rows("l", 0, 4)))]
        fates = item_fates(sticky_replay(series, StickySetting(0.5)).rows, ["run-0"], ["l0", "l1", "zz"])
        self.assertEqual(fates, [{"run_id": "run-0", "members": 2, "topics": f"{new_topic_id('run-0', 0)}:2"}])


if __name__ == "__main__":
    unittest.main()
