"""Offline scoring of trend detectors on a backtest series."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_processor.detection_backtest import (
    PRODUCTION_GRID,
    Event,
    RunSnapshot,
    TopicSnapshot,
    evaluate_series,
    load_events,
    match_event,
    match_quality,
    matching_events,
    pick_best,
    scope_audit,
    score,
    topic_continuity,
)
from trend_processor.lab import evaluation_series
from trend_processor.processing.signals import Member
from trend_processor.worker.schemas import ProcessingParameters

START = datetime(2026, 10, 25, 0, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
LIFECYCLE = {"min_items_enough_data": 10, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3, "falling_windows_to_end": 2}
PARAMS = ProcessingParameters.model_validate({
    "max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 12,
    "coverage_start": "2026-10-15T00:00:00+00:00", "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5,
    "umap_components": 2, "seed": 42, "topic_match_threshold": 0.8, "score": {}, "lifecycle": LIFECYCLE})
EVENT = Event("concert", "event", START + 24 * HOUR, re.compile("concert", re.IGNORECASE))
CONTROL = Event("gold", "ongoing", None, re.compile("gold", re.IGNORECASE))


def steady(at: datetime, per_window: int, word: str, days: int = 4) -> tuple[list[Member], list[str]]:
    """Members posting `per_window` times in every 6-hour window for `days` days before `at`."""

    members = [Member(at - HOUR * (6 * window + 1 + index % 4), "threads", f"threads:{word}{index % 6}")
               for window in range(days * 4) for index in range(per_window)]
    return members, [f"{word} news"] * len(members)


def run_at(at: datetime, surge: int) -> RunSnapshot:
    """A run with a steady gold topic and a concert topic that gets `surge` extra posts in the current window."""

    gold_members, gold_texts = steady(at, 50, "gold")
    concert_members, concert_texts = steady(at, 2, "concert")
    extra = [Member(at - HOUR * (1 + index % 4), "tiktok", f"tiktok:fan{index}") for index in range(surge)]
    topics = (TopicSnapshot("gold-topic", "Gold", tuple(gold_members), match_event(gold_texts, [EVENT, CONTROL], 0.5), None),
              TopicSnapshot("concert-topic", "Concert", tuple(concert_members + extra),
                            match_event(concert_texts + ["concert night"] * surge, [EVENT, CONTROL], 0.5), None))
    selected = tuple(member.published_at for topic in topics for member in topic.members)
    return RunSnapshot(f"run-{at:%d%H}", at, PARAMS, selected, frozenset(), topics)


class MatchTests(unittest.TestCase):
    """Topics match events by the share of matching member texts."""

    def test_match_event_needs_the_share(self) -> None:
        """Half of the members is enough at share 0.5; the best-matching event wins."""

        self.assertEqual(match_event(["concert a", "concert b", "x", "y"], [EVENT, CONTROL], 0.5), "concert")
        self.assertIsNone(match_event(["concert a", "x", "y"], [EVENT, CONTROL], 0.5))
        self.assertIsNone(match_event([], [EVENT], 0.5))
        self.assertEqual(matching_events("Gold and concert", [EVENT, CONTROL]), frozenset({"concert", "gold"}))

    def test_load_events(self) -> None:
        """Events and controls load with their onsets and rules."""

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.json"
            path.write_text(json.dumps({"match_share": 0.5, "events": [{"id": "a", "start": "2026-10-25T07:00:00+07:00", "rule": "olympia"}],
                                        "controls": [{"id": "b", "kind": "ongoing", "rule": "gold"}]}), encoding="utf-8")
            events, share = load_events(path)
        self.assertEqual(share, 0.5)
        self.assertEqual([(event.id, event.kind) for event in events], [("a", "event"), ("b", "ongoing")])
        self.assertEqual(events[0].start, START)
        self.assertTrue(events[0].pattern.search("OLYMPIA"))


class ScoreTests(unittest.TestCase):
    """Onsets, recall, delay and false alarms."""

    def test_score_counts_onsets_once(self) -> None:
        """A topic detected in consecutive runs is one onset; delay is measured from the event start."""

        runs = [run_at(START + 6 * HOUR * step, 0) for step in range(8)]
        labels = {(run.run_id, "concert-topic"): "concert" for run in runs} | {(run.run_id, "gold-topic"): "gold" for run in runs}
        detected = {(runs[5].run_id, "concert-topic"): True, (runs[6].run_id, "concert-topic"): True, (runs[2].run_id, "gold-topic"): True}
        result = score(runs, detected, labels, [EVENT, CONTROL])
        self.assertEqual(result["onsets"], 2)
        self.assertEqual(result["recall"], 1.0)
        self.assertEqual(result["first_detection_hours"], {"concert": 6.0})
        self.assertEqual(result["control_onsets"], 1)
        self.assertEqual(result["false_alarms_per_day"], round(1 / 1.75, 2))

    def test_detection_outside_the_horizon_is_missed(self) -> None:
        """Detecting three days late does not count as finding the event."""

        runs = [run_at(START + 24 * HOUR * step, 0) for step in range(5)]
        labels = {(run.run_id, "concert-topic"): "concert" for run in runs}
        result = score(runs, {(runs[4].run_id, "concert-topic"): True}, labels, [EVENT])
        self.assertEqual((result["recall"], result["events_found"]), (0.0, 0))

    def test_early_and_continuing_detection_counts(self) -> None:
        """A subject flagged since before the tolerance window and still flagged after the start is found."""

        runs = [run_at(START + 12 * HOUR * step, 0) for step in range(6)]
        labels = {(run.run_id, "concert-topic"): "concert" for run in runs}
        detected = {(run.run_id, "concert-topic"): True for run in runs}
        result = score(runs, detected, labels, [EVENT])
        self.assertEqual(result["onsets"], 1)
        self.assertEqual(result["first_detection_hours"], {"concert": -24.0})

    def test_events_outside_the_series_are_not_scored(self) -> None:
        """A series that ends before the event starts has nothing to recall."""

        runs = [run_at(START + 6 * HOUR * step, 0) for step in range(3)]
        result = score(runs, {}, {}, [EVENT])
        self.assertEqual((result["events"], result["recall"]), (0, None))

    def test_pick_best_respects_the_budget(self) -> None:
        """The best recall within the false-alarm budget wins; ties go to the shorter delay."""

        rows = [{"detector": "old", "recall": 1.0, "median_delay_hours": 0, "false_alarms_per_day": 9},
                {"detector": "new:a", "recall": 1.0, "median_delay_hours": 12, "false_alarms_per_day": 5},
                {"detector": "new:b", "recall": 0.5, "median_delay_hours": 6, "false_alarms_per_day": 1},
                {"detector": "new:c", "recall": 0.5, "median_delay_hours": 0, "false_alarms_per_day": 2}]
        self.assertEqual(pick_best(rows, 2)["detector"], "new:c")
        self.assertIsNone(pick_best(rows[:2], 2))


class SeriesTests(unittest.TestCase):
    """The detectors run end to end on a synthetic series."""

    def test_new_detector_finds_the_surge_and_ignores_the_steady_topic(self) -> None:
        """Only the concert surge after its start is detected by the default new setting."""

        runs = [run_at(START + 6 * HOUR * step, 40 if step >= 4 else 0) for step in range(8)]
        summary, detail = evaluate_series(runs, [EVENT, CONTROL], grid={"z_threshold": (6.0,), "baseline_mode": ("count", "share")},
                                          scope_variants=())
        rows = {row["detector"]: row for row in summary}
        self.assertEqual(set(rows), {"old", "bertrend", "new:z_threshold=6.0,baseline_mode=count", "new:z_threshold=6.0,baseline_mode=share"})
        new = rows["new:z_threshold=6.0,baseline_mode=share"]
        self.assertEqual((new["recall"], new["control_onsets"], new["unmatched_onsets"]), (1.0, 0, 0))
        self.assertEqual(new["first_detection_hours"], {"concert": 0.0})
        default = [row for row in detail if row["detector"] == "new:z_threshold=6.0,baseline_mode=share" and row["decision"] == "TRUE"]
        self.assertTrue(default)
        self.assertTrue(all(row["event"] == "concert" and row["topic"] == "Concert" for row in default))
        self.assertEqual(len({tuple(row) for row in detail}), 1, "every detection row must share one column set")


class ScopeTests(unittest.TestCase):
    """GENERAL-scope variants, the scope audit and topic continuity on a synthetic series."""

    def general_series(self) -> list[RunSnapshot]:
        """The surge series with the concert topic scoped GENERAL by the LLM."""

        runs = []
        for step in range(8):
            run = run_at(START + 6 * HOUR * step, 40 if step >= 4 else 0)
            topics = tuple(TopicSnapshot(topic.topic_id, topic.name, topic.members, topic.event, topic.flagged,
                                         scope="GENERAL" if topic.topic_id == "concert-topic" else "EVENT",
                                         scope_probabilities={"GENERAL": 0.7, "EVENT": 0.3})
                           for topic in run.topics)
            runs.append(RunSnapshot(run.run_id, run.evaluated_at, run.params, run.selected, run.seed_channels, topics))
        return runs

    def test_scope_variants_are_scored(self) -> None:
        """Blocking GENERAL loses the event; allowing keeps it; a low raised threshold keeps it too."""

        summary, _detail = evaluate_series(self.general_series(), [EVENT, CONTROL], grid={"z_threshold": (6.0,)},
                                           scope_variants=({"general_scope": "allow"}, {"general_scope": "block"},
                                                           {"general_scope": "raise", "general_z_threshold": 8.0}))
        rows = {row["detector"]: row for row in summary}
        self.assertEqual(rows["scope:general_scope=allow"]["recall"], 1.0)
        self.assertEqual(rows["scope:general_scope=block"]["recall"], 0.0)
        self.assertEqual(rows["scope:general_scope=raise,general_z_threshold=8.0"]["recall"], 1.0)

    def test_scope_audit_lists_opened_topics_with_their_scope(self) -> None:
        """Every topic opened at the default setting appears once, with an empty review column."""

        runs = self.general_series()
        _summary, detail = evaluate_series(runs, [EVENT, CONTROL], grid={"z_threshold": (6.0,)},
                                           scope_variants=({"general_scope": "allow"}, {"general_scope": "block"}))
        audit = scope_audit(runs, detail)
        self.assertEqual([row["topic_id"] for row in audit], ["concert-topic"])
        self.assertEqual((audit[0]["scope"], audit[0]["event"], audit[0]["review_scope"]), ("GENERAL", "concert", ""))
        self.assertEqual(audit[0]["scope_probabilities"], "GENERAL=0.70;EVENT=0.30")
        self.assertTrue(all(row["scope"] in ("GENERAL", "EVENT") for row in detail))
        self.assertFalse(any(row["detector"] == "scope:general_scope=block" for row in detail), "only the allow variant is kept")

    def test_topic_continuity(self) -> None:
        """An event that moves to a new topic ID counts one change; runs with few matching documents are skipped.

        Topic "a" is a general topic (20 members) holding the event's first posts, then becomes mostly the
        event (10 members); only changes from then on count as breaking the event's own topic.
        """

        def run(index: int, counts: dict[str, int], sizes: dict[str, int]) -> RunSnapshot:
            topics = tuple(TopicSnapshot(topic_id, topic_id, tuple(Member(START, "news", None) for _ in range(sizes[topic_id])), None,
                                         None, event_counts={"concert": count})
                           for topic_id, count in counts.items())
            return RunSnapshot(f"run-{index}", START + 6 * HOUR * index, PARAMS, (), frozenset(), topics)

        runs = [run(0, {"a": 2}, {"a": 20}), run(1, {"a": 8, "b": 2}, {"a": 20, "b": 5}), run(2, {"a": 9, "b": 1}, {"a": 10, "b": 5}),
                run(3, {"b": 6, "a": 4}, {"a": 10, "b": 8})]
        (row,) = topic_continuity(runs, [EVENT, CONTROL])
        self.assertEqual((row["event"], row["runs_measured"], row["main_topics"], row["main_topic_changes"], row["holding_topics"]),
                         ("concert", 3, 2, 1, 2))
        self.assertEqual(row["median_main_share"], 0.8)
        self.assertEqual(row["main_sequence"], "a*2 b*1")
        self.assertEqual(row["changes_after_own_topic"], 1, "a is the event's own topic from run 2 (9 of 10), then b takes over")
        general_only = [run(0, {"a": 8}, {"a": 100}), run(1, {"b": 8}, {"b": 100})]
        self.assertIsNone(topic_continuity(general_only, [EVENT, CONTROL])[0]["changes_after_own_topic"])

    def test_match_quality(self) -> None:
        """Continued topics report their overlap; a link with almost no shared items is a suspect."""

        def run(index: int, topics: dict[str, set[str]]) -> RunSnapshot:
            snapshots = tuple(TopicSnapshot(topic_id, topic_id, (), None, None, items=frozenset(members))
                              for topic_id, members in topics.items())
            return RunSnapshot(f"run-{index}", START + 6 * HOUR * index, PARAMS, (), frozenset(), snapshots)

        a, b = {f"a{n}" for n in range(10)}, {f"b{n}" for n in range(10)}
        runs = [run(0, {"t1": a, "t2": b}), run(1, {"t1": a | {"a10"}, "t3": {"c1"}}), run(2, {"t1": b, "t2": b})]
        first, second = match_quality(runs)
        self.assertEqual((first["continued"], first["new"], first["vanished"], first["suspect_links"]), (1, 1, 1, 0))
        self.assertEqual(first["median_overlap"], round(10 / 11, 3))
        self.assertEqual((second["continued"], second["new"], second["suspect_links"], second["min_overlap"]), (2, 0, 1, 0.0))


class GridTests(unittest.TestCase):
    """The production grid is the single default setting, named like its row in the full grid."""

    def test_production_grid_scores_only_the_default(self) -> None:
        """One new-detector row whose name matches the full grid's default row."""

        runs = [run_at(START + 6 * HOUR * step, 40 if step >= 4 else 0) for step in range(8)]
        summary, _detail = evaluate_series(runs, [EVENT, CONTROL], PRODUCTION_GRID, scope_variants=())
        names = [row["detector"] for row in summary if row["detector"].startswith("new:")]
        self.assertEqual(names, ["new:z_threshold=6.0,min_items=10,min_channels=3,baseline_mode=share,windows_hours=()"])


class EvaluationSeriesTests(unittest.TestCase):
    """Backtest times are evenly spaced and inclusive."""

    def test_series_times(self) -> None:
        """Start and end included; naive times and empty ranges are rejected."""

        times = evaluation_series(START, START + 12 * HOUR, 6 * HOUR)
        self.assertEqual(times, [START, START + 6 * HOUR, START + 12 * HOUR])
        with self.assertRaises(ValueError):
            evaluation_series(START.replace(tzinfo=None), START, 6 * HOUR)
        with self.assertRaises(ValueError):
            evaluation_series(START, START - HOUR, 6 * HOUR)


if __name__ == "__main__":
    unittest.main()
