"""Tests of the loose post simulation on small hand-made series."""

from __future__ import annotations

import unittest
from collections.abc import Sequence

from diagnose import jump_causes, label_precision, watch_after_kept
from simulate import (
    EXACT,
    SKIPPED,
    UNKNOWN,
    check_knowledge,
    compare_trends,
    count_all,
    count_clusters,
    count_flips,
    estimated_outcomes,
    flip_bounds,
    measure_jumps,
    simulate,
    stored_outcomes,
)
from trend_processor.worker.schemas import TrendParameters
from verify import compare_with_stored

HOUR = 3600.0
START = 1_800_000_000.0
PARAMS = TrendParameters(open_min_posts=4, open_min_channels=2, open_min_sources=2, close_below_posts=2, close_after_runs=2, emerging_runs=1,
                         outage_min_open_posts=4)


def make_topic(at: float, cluster: int, loose: int) -> dict:
    """Return a topic whose posts are one hour old, spread over many channels and three sources."""

    rows = [[("news", "tiktok", "threads")[index % 3], f"c{index}", at - HOUR, int(index >= cluster)] for index in range(cluster + loose)]
    return {"cluster": cluster, "loose": loose, "recent": rows}


def make_run(position: int, topics: dict[str, tuple[int, int]], outcomes: dict[str, str], *, one_story: float = 1.0, merge: Sequence[str] = ()) -> dict:
    """Return an exported run with one cluster per topic that has cluster posts."""

    at = START + position * 6 * HOUR
    checks = [{"kind": "MATTER", "topic_id": topic_id, "other_topic_id": None, "outcome": outcome} for topic_id, outcome in outcomes.items()]
    if merge:
        checks.append({"kind": "PAIR", "topic_id": merge[0], "other_topic_id": merge[1], "outcome": "MERGED"})
    return {"run_id": f"run{position}", "evaluated_at": at, "topics": {topic_id: make_topic(at, *sizes) for topic_id, sizes in topics.items()},
            "checks": checks, "observations": [],
            "clusters": [{"size": sizes[0], "action": "JOINED", "topic_id": topic_id, "one_story": one_story} for topic_id, sizes in topics.items() if sizes[0]]}


def replay(runs: list[dict], counting=count_all):
    """Simulate with the stored outcomes."""

    return simulate(runs, PARAMS, counting, stored_outcomes(runs))


class SimulateTest(unittest.TestCase):
    """Opening, following and closing with and without loose posts."""

    def test_loose_posts_decide_when_a_trend_opens(self) -> None:
        """A topic that reaches the threshold only with loose posts opens later without them."""

        runs = [make_run(0, {"a": (3, 1)}, {"a": "KEPT"}), make_run(1, {"a": (4, 0)}, {"a": "KEPT"})]
        self.assertEqual([trend.opened for trend in replay(runs).trends], [0])
        self.assertEqual([trend.opened for trend in replay(runs, count_clusters).trends], [1])

    def test_watched_topic_does_not_open(self) -> None:
        """The latest check must have passed, also when it was made in an earlier run."""

        runs = [make_run(0, {"a": (2, 0)}, {"a": "WATCH"}), make_run(1, {"a": (9, 0)}, {})]
        self.assertEqual(replay(runs).trends, [])

    def test_trend_ends_after_quiet_runs(self) -> None:
        """Loose posts can keep a trend open that ends without them."""

        runs = [make_run(0, {"a": (5, 0)}, {"a": "KEPT"}), make_run(1, {"a": (0, 3)}, {}), make_run(2, {"a": (0, 3)}, {})]
        self.assertIsNone(replay(runs).trends[0].ended)
        ended = replay(runs, count_clusters).trends[0]
        self.assertEqual((ended.ended, ended.reason), (2, "COOLED_DOWN"))

    def test_removed_topic_closes_and_may_return(self) -> None:
        """A take-down ends the trend; a later cluster that passes opens a new one."""

        runs = [make_run(0, {"a": (5, 0)}, {"a": "KEPT"}), make_run(1, {"a": (5, 0)}, {"a": "REMOVED"}), make_run(2, {}, {}),
                make_run(3, {"a": (5, 0)}, {"a": "KEPT"})]
        self.assertEqual([(trend.opened, trend.ended, trend.reason) for trend in replay(runs).trends], [(0, 1, "TOPIC_REMOVED"), (3, None, None)])

    def test_merge_keeps_the_oldest_trend(self) -> None:
        """The older trend moves to the surviving topic and the other one ends."""

        runs = [make_run(0, {"b": (5, 0)}, {"b": "KEPT"}), make_run(1, {"a": (5, 0), "b": (5, 0)}, {"a": "KEPT", "b": "KEPT"}),
                make_run(2, {"a": (9, 0)}, {"a": "KEPT"}, merge=("a", "b"))]
        first, second = replay(runs).trends
        self.assertEqual((first.topic_id, first.ended), ("a", None))
        self.assertEqual((second.ended, second.reason), (2, "TOPIC_MERGED"))


class CheckTest(unittest.TestCase):
    """What is known about a check once it reads only cluster posts."""

    def test_knowledge(self) -> None:
        """Without loose posts the stored answer stands; under ten cluster posts nobody asks."""

        run = make_run(0, {"a": (20, 0), "b": (9, 30), "c": (10, 1)}, {})
        self.assertEqual([check_knowledge(run, topic_id) for topic_id in "abc"], [EXACT, SKIPPED, UNKNOWN])

    def test_estimate(self) -> None:
        """Only a watched topic with loose posts and one-story clusters is turned into a passed one; take-downs stay."""

        topics = {"exact": (20, 0), "mixed": (20, 5), "small": (3, 9), "gone": (3, 9)}
        outcomes = {"exact": "WATCH", "mixed": "WATCH", "small": "KEPT", "gone": "REMOVED"}
        self.assertEqual(estimated_outcomes([make_run(0, topics, outcomes)], 0.7), [{"exact": "WATCH", "mixed": "KEPT", "gone": "REMOVED"}])
        self.assertEqual(estimated_outcomes([make_run(0, topics, outcomes, one_story=0.1)], 0.7)[0]["mixed"], "WATCH")

    def test_flips(self) -> None:
        """Only changes between passed and watched count, and runs without a check are skipped over."""

        self.assertEqual(count_flips([{"a": "KEPT"}, {}, {"a": "WATCH"}, {"a": "REMOVED"}, {"a": "KEPT"}]), {"a": 1})

    def test_flip_bounds(self) -> None:
        """Unknown checks take the value that gives the fewest or the most flips."""

        self.assertEqual(flip_bounds(["KEPT", None, "KEPT"]), (0, 2))
        self.assertEqual(flip_bounds(["KEPT", None, "WATCH"]), (1, 1))
        self.assertEqual(flip_bounds(["KEPT", "REMOVED", "WATCH"]), (0, 0))

    def test_watch_after_kept_uses_the_loose_share(self) -> None:
        """A check counts in the band of the run it was made in."""

        runs = [make_run(0, {"a": (20, 0)}, {"a": "KEPT"}), make_run(1, {"a": (10, 10)}, {"a": "WATCH"}), make_run(2, {"a": (20, 0)}, {"a": "KEPT"})]
        self.assertEqual(watch_after_kept(runs), {"50% and more": {"checks": 1, "watched": 1}})


class CompareTest(unittest.TestCase):
    """Matching trends of two replays and measuring jumps."""

    def test_lost_late_early_and_split(self) -> None:
        """Every way a trend can change is told apart."""

        runs = [make_run(0, {"late": (3, 2), "lost": (1, 9), "split": (5, 0)}, {"late": "KEPT", "lost": "KEPT", "split": "KEPT"}),
                make_run(1, {"late": (5, 0), "split": (0, 5)}, {}), make_run(2, {"split": (0, 5)}, {}), make_run(3, {"split": (5, 0)}, {})]
        base, other = replay(runs), replay(runs, count_clusters)
        rows, extra = compare_trends(base.trends, other.trends, {}, len(runs))
        found = {row["topic_id"]: row for row in rows}
        self.assertTrue(found["lost"]["lost"])
        self.assertEqual((found["late"]["delay"], found["late"]["pieces"]), (1, 1))
        self.assertEqual((found["split"]["pieces"], found["split"]["variant_ended"]), (2, [2, None]))
        self.assertEqual(extra, [])

    def test_merged_trend_is_not_a_piece_of_the_survivor(self) -> None:
        """Both trends of a merge match themselves only."""

        runs = [make_run(0, {"a": (5, 0)}, {"a": "KEPT"}), make_run(1, {"a": (5, 0), "b": (5, 0)}, {"b": "KEPT"}),
                make_run(2, {"a": (9, 0)}, {}, merge=("a", "b"))]
        base = replay(runs)
        rows, _extra = compare_trends(base.trends, base.trends, {"b": "a"}, len(runs))
        self.assertEqual([(row["pieces"], row["delay"], row["early"]) for row in rows], [(1, 0, 0), (1, 0, 0)])

    def test_jumps(self) -> None:
        """A jump must double and also differ by enough posts."""

        runs = [make_run(0, {"a": (10, 0), "b": (5, 0)}, {"a": "KEPT", "b": "KEPT"}), make_run(1, {"a": (10, 25), "b": (12, 0)}, {})]
        base = replay(runs)
        self.assertEqual(measure_jumps(base, base)["large_per_topic"], {"a": 1})
        self.assertEqual(measure_jumps(base, replay(runs, count_clusters))["large"], 0)

    def test_jump_causes(self) -> None:
        """A jump loose posts used to hide is new, and a topic without a cluster is told apart from a shrinking one."""

        runs = [make_run(0, {"gone": (40, 0), "small": (50, 0)}, {"gone": "KEPT", "small": "KEPT"}), make_run(1, {"gone": (0, 40), "small": (5, 0)}, {})]
        self.assertEqual(jump_causes(replay(runs), replay(runs, count_clusters), runs), {"had_clusters": 1, "new_no_cluster": 1})

    def test_verification_reports_a_difference(self) -> None:
        """A stored row the replay does not reproduce lowers the share and is listed."""

        runs = [make_run(0, {"a": (5, 0)}, {"a": "KEPT"})]
        base = replay(runs)
        runs[0]["observations"] = [{"topic_id": "a", **base.rows[0]["a"]}]
        self.assertEqual(compare_with_stored(base, runs, [])["same_counts"], 1.0)
        runs[0]["observations"][0]["posts_24h"] = 6
        checked = compare_with_stored(base, runs, [])
        self.assertEqual((checked["same_counts"], checked["same_state"], len(checked["differences"])), (0.0, 1.0, 1))

    def test_label_precision(self) -> None:
        """The story of a topic comes from its cluster posts; topics that are mostly noise are left out."""

        items = {"ids": ["1", "2", "3", "4"], "runs": {"run0": [[0, "a", 0, 0], [1, "a", 1, 0], [2, "a", 1, 0], [3, "b", 0, 0]]}}
        labels = {"1": "olympia", "2": "olympia", "3": "noise", "4": "noise"}
        self.assertEqual(label_precision([{"run_id": "run0"}], items, labels, {"a": "Olympia"}),
                         {"Olympia": {"story": "olympia", "cluster_on": 1, "cluster_posts": 1, "loose_on": 1, "loose_posts": 2}})


if __name__ == "__main__":
    unittest.main()
