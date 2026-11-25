"""In-memory replay of MATCH_TOPICS over stored clusters (`lab rematch`)."""

from __future__ import annotations

import re
import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.detection_backtest import Event, RunSnapshot, TopicSnapshot
from trend_processor.processing.matching import new_topic_id
from trend_processor.rematch import (
    RematchSetting,
    StoredCluster,
    StoredRun,
    assignment_rows,
    event_metrics,
    rematch,
    rematch_detail,
    topic_metrics,
    with_scopes,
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



A, B, C = (np.eye(3, dtype=np.float32)[index] for index in range(3))
JOIN = RematchSetting("shared_items", min_overlap=0.2, join_overlap=0.5)


class RoundTwoKnobTests(unittest.TestCase):
    """Many-to-one joins, SUPERSEDED retirement and the meaning anchor (v0.7 round 2)."""

    def split_series(self, second_half_start: int = 10) -> list[StoredRun]:
        """Topic `g` (20 items) then splits into two clusters of 10 items each."""

        return [run(0, cluster(0, A, "g", 20), cluster(1, B, "s", 10)),
                run(1, cluster(0, A, "g", 10), cluster(1, A, "g", 10, start=second_half_start), cluster(2, B, "s", 10))]

    def test_one_to_one_turns_a_split_half_into_a_new_topic(self) -> None:
        """Without joins the half that lost the ID becomes a new topic."""

        assigned = rematch(self.split_series(), RematchSetting("shared_items", min_overlap=0.2))
        self.assertEqual(assigned["run-1"][0], new_topic_id("run-0", 0))
        self.assertEqual(assigned["run-1"][1], new_topic_id("run-1", 1))

    def test_join_puts_both_halves_in_the_parent_topic(self) -> None:
        """With a join overlap the second half continues the parent and counts as a join."""

        result = rematch_detail(self.split_series(), JOIN)
        parent = new_topic_id("run-0", 0)
        self.assertEqual(result.assigned["run-1"], {0: parent, 1: parent, 2: new_topic_id("run-0", 1)})
        self.assertEqual(result.joined["run-1"], 1)

    def test_join_needs_the_overlap(self) -> None:
        """A cluster holding too few of the parent's items stays a new topic."""

        mixed = StoredCluster(1, A, cluster(1, A, "g", 3, start=15).rows + cluster(1, A, "n", 7).rows)
        series = [run(0, cluster(0, A, "g", 20)), run(1, cluster(0, A, "g", 15), mixed)]
        assigned = rematch(series, JOIN)
        self.assertEqual(assigned["run-1"][1], new_topic_id("run-1", 1))

    def test_join_cos_needs_a_sibling_that_looks_alike(self) -> None:
        """A half pointing elsewhere than the cluster that kept the topic does not join."""

        series = [run(0, cluster(0, A, "g", 20), cluster(1, B, "s", 10), cluster(2, C, "c", 10)),
                  run(1, cluster(0, A, "g", 10), cluster(1, C, "g", 10, start=10), cluster(2, B, "s", 10))]
        guarded = rematch(series, RematchSetting("shared_items", min_overlap=0.2, join_overlap=0.5, join_min_cos=0.5))
        self.assertEqual(guarded["run-1"][1], new_topic_id("run-1", 1))
        self.assertEqual(rematch(series, JOIN)["run-1"][1], new_topic_id("run-0", 0))

    def test_no_union_keeps_only_the_kept_cluster_items(self) -> None:
        """Without union, items of a joined half do not let the topic take a later cluster made of them."""

        half = StoredCluster(1, A, cluster(1, A, "g", 6, start=12).rows + cluster(1, A, "h", 4).rows)
        series = [run(0, cluster(0, A, "g", 20)), run(1, cluster(0, A, "g", 12), half), run(2, cluster(0, A, "h", 4))]
        union = rematch(series, JOIN)
        no_union = rematch(series, RematchSetting("shared_items", min_overlap=0.2, join_overlap=0.5, join_union=False))
        parent = new_topic_id("run-0", 0)
        self.assertEqual((union["run-1"][1], no_union["run-1"][1]), (parent, parent))
        self.assertEqual(union["run-2"][0], parent)
        self.assertEqual(no_union["run-2"][0], new_topic_id("run-2", 0))

    def test_supersede_retires_a_topic_whose_items_moved(self) -> None:
        """Two topics merging into one cluster: the one that lost retires and never returns."""

        series = [run(0, cluster(0, A, "x", 12), cluster(1, B, "y", 10)),
                  run(1, StoredCluster(0, A, cluster(0, A, "x", 12).rows + cluster(0, A, "y", 10).rows)),
                  run(2, cluster(0, B, "y", 10))]
        result = rematch_detail(series, RematchSetting("shared_items", min_overlap=0.2, supersede_share=0.5))
        x, y = new_topic_id("run-0", 0), new_topic_id("run-0", 1)
        self.assertEqual(result.assigned["run-1"][0], x)
        self.assertEqual(result.superseded, {y: ("run-1", x)})
        self.assertEqual(result.assigned["run-2"][0], x)

    def test_anchor_rejects_a_cluster_that_lost_the_meaning(self) -> None:
        """Same items but a centroid far from the topic's birth centroid start a new topic."""

        series = [run(0, cluster(0, A, "g", 10), cluster(1, B, "s", 10)),
                  run(1, cluster(0, C, "g", 10), cluster(1, B, "s", 10))]
        anchored = rematch(series, RematchSetting("shared_items", min_overlap=0.2, anchor_min=0.3))
        self.assertEqual(anchored["run-1"][0], new_topic_id("run-1", 0))
        self.assertEqual(anchored["run-1"][1], new_topic_id("run-0", 1))
        self.assertEqual(rematch(series, RematchSetting("shared_items", min_overlap=0.2))["run-1"][0], new_topic_id("run-0", 0))

    def test_knobs_need_shared_items_and_name_them(self) -> None:
        """Centroid mode rejects the knobs; the setting name lists the knobs that are on."""

        with self.assertRaises(ValueError):
            rematch([run(0, cluster(0, A, "g", 2))], RematchSetting("centroid", join_overlap=0.5))
        self.assertEqual(RematchSetting("shared_items", min_overlap=0.2, join_overlap=0.5, anchor_min=0.3).name,
                         "shared_items:min_overlap=0.2,join=0.5,anchor=0.3")

    def test_topic_metrics_count_one_run_topics_and_duplicates(self) -> None:
        """The split half is a one-run topic and a duplicate of its parent; joining removes both."""

        series = self.split_series() + [run(2, cluster(0, A, "g", 20), cluster(1, B, "s", 10))]
        one_to_one = topic_metrics(series, rematch(series, RematchSetting("shared_items", min_overlap=0.2)), long_lived_runs=2)
        joined = topic_metrics(series, rematch(series, JOIN), long_lived_runs=2)
        self.assertEqual((one_to_one["topics"], one_to_one["one_run_topics"], one_to_one["duplicate_pairs_per_run_median"]), (3, 1, 0))
        self.assertEqual((joined["topics"], joined["one_run_topics"], joined["born_after_first_run"]), (2, 0, 0))
        self.assertEqual(joined["drift_cos_median"], 1.0)


def snapshot_topic(topic_id: str, size: int, event_hits: int, event: str | None = None) -> TopicSnapshot:
    """Return a topic of `size` members, `event_hits` of them matching event `e`."""

    return TopicSnapshot(topic_id=topic_id, name=topic_id, members=tuple(() for _ in range(size)), event=event, flagged=None,
                         scope=None, scope_probabilities={}, event_counts=Counter({"e": event_hits}), items=frozenset())


class ReplayMetricTests(unittest.TestCase):
    """Event purity and borrowed scopes of a replay."""

    def test_event_metrics_report_purity_of_the_main_topic(self) -> None:
        """A swallowed event shows as a low purity of its main topic."""

        events = [Event("e", "event", T, re.compile("e")), Event("c", "ongoing", None, re.compile("c"))]
        series = [RunSnapshot("run-0", T, None, (), frozenset(), (snapshot_topic("big", 40, 10, "e"), snapshot_topic("own", 5, 1)))]
        self.assertEqual(event_metrics(series, events), [{"event": "e", "topics": 1, "main_purity_median": 0.25}])

    def test_with_scopes_takes_the_majority_of_original_scopes(self) -> None:
        """A replayed topic gets the scope most of its documents had in their original topics."""

        series = [RunSnapshot("run-0", T, None, (), frozenset(), (snapshot_topic("t", 3, 0),))]
        rows = {"run-0": [{"topic_id": "t", "document_id": f"d{n}"} for n in range(3)]}
        scopes = {("run-0", "d0"): "EVENT", ("run-0", "d1"): "EVENT", ("run-0", "d2"): "GENERAL"}
        self.assertEqual(with_scopes(series, rows, scopes)[0].topics[0].scope, "EVENT")


if __name__ == "__main__":
    unittest.main()
