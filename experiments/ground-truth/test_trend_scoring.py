"""Unit tests for the trend label scorer on synthetic data."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_scoring import (
    RunResult,
    StoredTrend,
    check_expectations,
    compare,
    detection,
    format_iso_utc,
    format_table,
    load_expectations,
    load_known_extra_events,
    parameter_summary,
    onset_from_labels,
    parse_labels,
    score_series,
    with_population,
)
from trend_taxonomy import TREND_LABELS

T0 = datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc)
EXPECTATIONS_PATH = Path(__file__).parent / "sets" / "trend-labels-20261127" / "expectations.json"
V2_DIR = Path(__file__).parent / "sets" / "benchmark-66k-v2"
V3_DIR = Path(__file__).parent / "sets" / "benchmark-66k-v3"


def expectation_table() -> dict:
    """Return an expectation table: every label 0.6/0.6/2, 24 h delay, onset T0; ecco tighter."""

    trends = {name: {"coverage_min": 0.6, "purity_min": 0.6, "fragments_max": 2,
                     "detection": {"max_delay_hours": 24}, "onset": "2026-10-25T00:00:00Z"} for name in TREND_LABELS}
    trends["france_unrest"]["detection"] = None
    return {"x_points": 5, "y_false_positives": 2, "trends": trends}


def label_rows(spec: dict[str, str], unsure: tuple[str, ...] = ()) -> list[dict]:
    """Build labels.jsonl rows from {content_item_id: label}."""

    return [{"content_item_id": item_id, "label": label, "unsure": item_id in unsure, "source": "news",
             "published_at": "2026-10-24T12:00:00Z", "reason": "test", "annotator": "test", "corrected": False}
            for item_id, label in spec.items()]


class ParseTests(unittest.TestCase):
    """Label parsing and expectation validation."""

    def test_rejects_unknown_label(self) -> None:
        with self.assertRaises(ValueError):
            parse_labels(label_rows({"a": "finance"}))

    def test_rejects_duplicate_id(self) -> None:
        with self.assertRaises(ValueError):
            parse_labels(label_rows({"a": "ecco"}) + label_rows({"a": "noise"}))

    def test_committed_expectations_cover_all_labels(self) -> None:
        table = load_expectations(EXPECTATIONS_PATH)
        self.assertEqual(set(table["trends"]), set(TREND_LABELS))
        self.assertEqual((table["x_points"], table["y_false_positives"]), (5, 2))
        self.assertIsNone(table["trends"]["france_unrest"]["detection"])

    def test_rejects_missing_label(self) -> None:
        table = expectation_table()
        del table["trends"]["ecco"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "expectations.json"
            path.write_text(json.dumps(table), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_expectations(path)


class PopulationTests(unittest.TestCase):
    """Two series scored on one population."""

    def test_union_and_intersect(self) -> None:
        run = RunResult("r", T0, frozenset({"a", "b"}), {"a": "t", "b": "t"})
        other = RunResult("o", T0, frozenset({"b", "c"}), {})
        union, common = with_population(run, other, "union"), with_population(run, other, "intersect")
        self.assertEqual((union.present, dict(union.topic_of)), ({"a", "b", "c"}, {"a": "t", "b": "t"}))
        self.assertEqual((common.present, dict(common.topic_of)), ({"b"}, {"b": "t"}))
        with self.assertRaises(ValueError):
            with_population(run, RunResult("o", T0 + timedelta(hours=6), frozenset(), {}), "union")


class HotPeriodTests(unittest.TestCase):
    """A topic that heats up again opens a second trend, which is a wave and not a duplicate."""

    def test_two_trends_of_one_topic(self) -> None:
        labels = parse_labels(label_rows({"a": "ecco", "b": "ecco", "c": "ecco", "n": "noise", "m": "noise"}))
        runs = [RunResult(f"r{n}", T0 + timedelta(hours=6 * n), frozenset("abcnm"), {"a": "t", "b": "t", "c": "t", "n": "x", "m": "x"}) for n in range(2)]
        trends = [StoredTrend(f"{topic}{n}", topic, T0 + timedelta(hours=6 * n), f"r{n}") for topic in "tx" for n in range(2)]
        report = score_series(labels, runs, trends, expectation_table())
        lifecycle = report["trends_by_label"]["ecco"]["lifecycle"]
        self.assertEqual((lifecycle["trend_count"], lifecycle["max_wave"]), (1, 2))
        self.assertEqual((report["false_positives"]["count"], report["false_positives"]["trends"]), (1, 4))


class OnsetTests(unittest.TestCase):
    """Onset derived from the daily curve."""

    def test_first_day_reaching_quarter_of_peak(self) -> None:
        rows = []
        # 1 stray post on 20/10, 3 on 22/10, 20 on 24/10 (VN dates; 05:00 UTC is 12:00 VN).
        for day, count in ((20, 1), (22, 3), (24, 20)):
            rows += [{"content_item_id": f"{day}-{index}", "label": "laos_na_visit", "unsure": False, "source": "news",
                      "published_at": f"2026-10-{day}T05:00:00Z"} for index in range(count)]
        onset = onset_from_labels(parse_labels(rows), "laos_na_visit")
        # Threshold max(3, ceil(0.25 * 20)) = 5, first reached on 24/10 -> 00:00 VN = 23/10 17:00 UTC.
        self.assertEqual(onset, datetime(2026, 10, 23, 17, tzinfo=timezone.utc))

    def test_no_documents(self) -> None:
        self.assertIsNone(onset_from_labels({}, "laos_na_visit"))


class SeriesTests(unittest.TestCase):
    """Per-label metrics, detection, false positives and the global share."""

    def setUp(self) -> None:
        # ecco: 8 docs; 6 in topic A, 2 in topic B (25% -> fragment). Topic A also holds 2 noise docs.
        # bigbang: 4 docs all unclustered. 1 unsure ecco doc in topic B must be ignored.
        spec = {f"e{i}": "ecco" for i in range(8)} | {f"b{i}": "bigbang" for i in range(4)}
        spec |= {"n0": "noise", "n1": "noise", "n2": "noise", "n3": "noise", "u0": "ecco"}
        self.labels = parse_labels(label_rows(spec, unsure=("u0",)))
        topic_of = {f"e{i}": "A" for i in range(6)} | {"e6": "B", "e7": "B", "n0": "A", "n1": "A", "n2": "C", "n3": "C", "u0": "B"}
        self.run = RunResult("r1", T0, frozenset(spec), topic_of)
        # Run r2 holds nothing of the labels except one noise doc outside the population.
        self.run2 = RunResult("r2", T0 + timedelta(hours=6), frozenset({"n0"}), {})
        self.trends = [StoredTrend("t-ecco", "A", T0 + timedelta(hours=10), "r1"),
                       StoredTrend("t-noise", "C", T0 + timedelta(hours=2), "r1")]

    def test_label_metrics(self) -> None:
        report = score_series(self.labels, [self.run2, self.run], self.trends, expectation_table())
        ecco = report["trends_by_label"]["ecco"]
        self.assertEqual(ecco["pairs"], 8)
        self.assertEqual(ecco["main_topic"], "A")
        self.assertEqual(ecco["coverage"], 0.75)
        self.assertEqual(ecco["purity"], 0.75)  # 6 ecco of 8 labeled pairs in A
        self.assertEqual(ecco["fragments"], 2)
        self.assertEqual(ecco["detection"]["delay_hours"], 10.0)
        self.assertTrue(ecco["all_met"])
        bigbang = report["trends_by_label"]["bigbang"]
        self.assertEqual((bigbang["main_topic"], bigbang["coverage"]), (None, 0.0))
        self.assertFalse(bigbang["detection"]["detected"])
        self.assertEqual(bigbang["met"], 0)
        # Labels without documents still appear and fail their checks.
        self.assertEqual(report["trends_by_label"]["olympia"]["pairs"], 0)
        self.assertEqual(len(report["trends_by_label"]), len(TREND_LABELS))

    def test_global_share_and_false_positives(self) -> None:
        report = score_series(self.labels, [self.run, self.run2], self.trends, expectation_table())
        # 13 labels x 4 checks + france_unrest x 3 checks; only ecco meets its 4.
        self.assertEqual(report["expectations_met"]["checked"], 13 * 4 + 3)
        self.assertEqual(report["expectations_met"]["met"], 4)
        self.assertEqual(report["false_positives"]["count"], 1)
        profiles = {profile["trend_id"]: profile for profile in report["stored_trends"]}
        self.assertEqual(profiles["t-noise"]["noise_share"], 1.0)
        self.assertFalse(profiles["t-ecco"]["false_positive"])
        self.assertEqual(report["labels"]["unsure_dropped"], 1)
        self.assertEqual(report["per_run"][0]["population"], 16)
        self.assertEqual(report["per_run"][0]["unclustered"], 4)
        self.assertEqual(report["per_run"][1]["population"], 1)
        self.assertIn("ecco", format_table(report))

    def test_without_trends_detection_is_not_counted(self) -> None:
        report = score_series(self.labels, [self.run], None, expectation_table())
        self.assertEqual(report["expectations_met"]["checked"], 14 * 3)
        self.assertIsNone(report["false_positives"]["count"])
        self.assertIsNone(report["trends_by_label"]["ecco"]["checks"][3]["met"])

    def test_partition_is_perfect_when_topics_match_labels(self) -> None:
        labels = parse_labels(label_rows({"e0": "ecco", "e1": "ecco", "b0": "bigbang", "b1": "bigbang", "n0": "noise"}))
        run = RunResult("r", T0, frozenset(labels), {"e0": "X", "e1": "X", "b0": "Y", "b1": "Y", "n0": "X"})
        report = score_series(labels, [run], [], expectation_table())
        self.assertEqual((report["partition"]["ari"], report["partition"]["nmi"]), (1.0, 1.0))
        self.assertEqual(report["partition"]["pairs"], 4)

    def test_compare_applies_decision_rule(self) -> None:
        baseline = score_series(self.labels, [self.run], self.trends, expectation_table())
        better = copy.deepcopy(baseline)
        better["expectations_met"]["percent"] += 6
        self.assertTrue(compare(baseline, better)["accept"])
        worse = copy.deepcopy(better)
        worse["trends_by_label"]["ecco"]["all_met"] = False
        verdict = compare(baseline, worse)
        self.assertEqual(verdict["regressed_labels"], ["ecco"])
        self.assertFalse(verdict["accept"])
        noisy = copy.deepcopy(better)
        noisy["false_positives"]["count"] += 3
        self.assertFalse(compare(baseline, noisy)["accept"])


class TrackedLabelTests(unittest.TestCase):
    """Which label a stored trend tracks, detection off the main topic and the false-positive flag."""

    def test_small_story_in_diluted_topic_is_tracked(self) -> None:
        # Topic D: all 3 laos docs of the run drowned in 13 noise docs (share 18.75%, recall 100%).
        spec = {f"l{i}": "laos_na_visit" for i in range(3)} | {f"n{i}": "noise" for i in range(13)}
        labels = parse_labels(label_rows(spec))
        topic_of = {item_id: "D" for item_id in spec}
        run = RunResult("r", T0, frozenset(spec), topic_of)
        report = score_series(labels, [run], [StoredTrend("t", "D", T0 + timedelta(hours=5), "r")], expectation_table())
        profile = report["stored_trends"][0]
        self.assertEqual((profile["tracked_label"], profile["tracked_share"]), ("laos_na_visit", 0.1875))
        self.assertFalse(profile["false_positive"])
        self.assertEqual(report["trends_by_label"]["laos_na_visit"]["detection"]["delay_hours"], 5.0)

    def test_minority_share_of_split_story_is_not_tracked(self) -> None:
        # Topic M holds 3 of 20 a2 docs among 20 noise docs: share 13%, recall 15%.
        spec = {f"a{i}": "a2_prison_escape" for i in range(20)} | {f"n{i}": "noise" for i in range(20)}
        labels = parse_labels(label_rows(spec))
        topic_of = {f"a{i}": ("M" if i < 3 else "P") for i in range(20)} | {f"n{i}": "M" for i in range(20)}
        run = RunResult("r", T0, frozenset(spec), topic_of)
        trends = [StoredTrend("t-m", "M", T0 + timedelta(hours=1), "r"), StoredTrend("t-p", "P", T0 + timedelta(hours=8), "r")]
        report = score_series(labels, [run], trends, expectation_table())
        profiles = {profile["trend_id"]: profile for profile in report["stored_trends"]}
        self.assertIsNone(profiles["t-m"]["tracked_label"])
        self.assertTrue(profiles["t-m"]["false_positive"])
        self.assertEqual(report["trends_by_label"]["a2_prison_escape"]["detection"]["trend_id"], "t-p")

    def test_trend_on_main_topic_of_another_label_does_not_detect(self) -> None:
        # Topic B is quan_nha_haha's main topic but bigbang dominates it: the trend detects bigbang only.
        spec = {f"b{i}": "bigbang" for i in range(10)} | {"q0": "quan_nha_haha", "q1": "quan_nha_haha"}
        labels = parse_labels(label_rows(spec))
        run = RunResult("r", T0, frozenset(spec), {item_id: "B" for item_id in spec})
        report = score_series(labels, [run], [StoredTrend("t", "B", T0, "r")], expectation_table())
        self.assertEqual(report["trends_by_label"]["quan_nha_haha"]["main_topic"], "B")
        self.assertFalse(report["trends_by_label"]["quan_nha_haha"]["detection"]["detected"])
        self.assertTrue(report["trends_by_label"]["bigbang"]["detection"]["detected"])


class CheckTests(unittest.TestCase):
    """Detection rules of one expectation row."""

    def entry(self, opened_at: datetime | None) -> dict:
        profiles = [{"trend_id": "t", "opened_at": format_iso_utc(opened_at), "tracked_label": "ecco"}] if opened_at else []
        return {"pairs": 10, "main_topic": "A", "coverage": 0.9, "purity": 0.9, "fragments": 1,
                "detection": detection(profiles, "ecco", T0)}

    def test_delay_limit(self) -> None:
        rule = {"coverage_min": 0.6, "purity_min": 0.6, "fragments_max": 1, "detection": {"max_delay_hours": 12}}
        self.assertTrue(check_expectations(self.entry(T0 + timedelta(hours=12)), rule, detection_measured=True)[3]["met"])
        self.assertFalse(check_expectations(self.entry(T0 + timedelta(hours=13)), rule, detection_measured=True)[3]["met"])
        self.assertFalse(check_expectations(self.entry(None), rule, detection_measured=True)[3]["met"])
        # Opening before the onset counts as on time.
        self.assertTrue(check_expectations(self.entry(T0 - timedelta(hours=3)), rule, detection_measured=True)[3]["met"])

    def test_before_deadline(self) -> None:
        rule = {"coverage_min": 0.5, "purity_min": 0.6, "fragments_max": 2, "detection": {"before": "2026-11-03T17:00:00Z"}}
        self.assertTrue(check_expectations(self.entry(T0 + timedelta(days=5)), rule, detection_measured=True)[3]["met"])
        self.assertFalse(check_expectations(self.entry(T0 + timedelta(days=10)), rule, detection_measured=True)[3]["met"])


class ParameterSummaryTest(unittest.TestCase):
    """Covers the processing parameters recorded in a report."""

    def test_flattens_sections_and_reports_only_changed_keys(self) -> None:
        runs = [{"min_cluster_size": 100, "detection": {"z_threshold": 3.0, "general_end_analyses": 2}},
                {"min_cluster_size": 100, "detection": {"z_threshold": 3.0, "general_end_analyses": 1}},
                {"min_cluster_size": 100, "detection": {"z_threshold": 3.0, "general_end_analyses": 2}}]

        summary = parameter_summary(runs)

        self.assertEqual({"detection.general_end_analyses": 2, "detection.z_threshold": 3.0, "min_cluster_size": 100}, summary["first"])
        self.assertEqual({"detection.general_end_analyses": [2, 1]}, summary["changed"])

    def test_key_missing_in_some_runs_counts_as_changed(self) -> None:
        summary = parameter_summary([{"reduction": "umap"}, {}])

        self.assertEqual({"reduction": ["umap", None]}, summary["changed"])

    def test_times_become_iso_strings(self) -> None:
        summary = parameter_summary([{"coverage_start": datetime(2026, 10, 20, 17, 0)}])

        self.assertEqual("2026-10-20T17:00:00Z", summary["first"]["coverage_start"])
        json.dumps(summary)

    def test_empty_series(self) -> None:
        self.assertEqual({"first": {}, "changed": {}}, parameter_summary([]))


class BenchmarkV2Tests(unittest.TestCase):
    """Covers unified benchmark.json (v2.1): tiers, extra events, lifecycle, analysis metadata and negative controls."""

    def test_v2_files_load_and_validate(self) -> None:
        table = load_expectations(V2_DIR)
        extras = table["known_extra_events"]
        self.assertEqual(table["schema_version"], "2.1")
        self.assertEqual(set(table["trends"]), set(TREND_LABELS))
        self.assertEqual(sum(entry["tier"] == "core" for entry in table["trends"].values()), 12)
        self.assertEqual(sum(entry["tier"] == "micro" for entry in table["trends"].values()), 2)
        self.assertEqual(len(extras), 6)
        self.assertEqual(len(table["negative_controls"]), 7)
        self.assertTrue((V2_DIR / "benchmark.json").exists())
        self.assertTrue((V2_DIR / "labels.jsonl").exists())
        for name, entry in table["trends"].items():
            self.assertTrue(entry["topic_analysis"]["canonical_name"], f"{name} missing canonical_name")
            self.assertTrue(entry["trend_analysis"]["major_timeline_events"], f"{name} missing major_timeline_events")

    def test_tiers_extra_events_lifecycle_and_negative_controls(self) -> None:
        table = load_expectations(V2_DIR)
        spec = (
            {f"b{i}": "bigbang" for i in range(6)}
            | {f"e{i}": "ecco" for i in range(4)}
            | {f"n{i}": "noise" for i in range(6)}
        )
        labels = parse_labels(label_rows(spec))
        topic_of = (
            {f"b{i}": "T_BB" for i in range(3)}
            | {f"b{i}": "T_BB_DUP" for i in range(3, 6)}
            | {f"e{i}": "T_ECCO" for i in range(4)}
            | {"n0": "T_LEARJET", "n1": "T_LEARJET", "n2": "T_GOLD", "n3": "T_GOLD", "n4": "T_JUNK", "n5": "T_JUNK"}
        )
        run = RunResult("r1", datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc), frozenset(spec), topic_of)
        trends = [
            StoredTrend("t-bb-1", "T_BB", datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc), "r1",
                        title="Concert BIGBANG", status="STABLE", wave=1),
            StoredTrend("t-bb-2", "T_BB_DUP", datetime(2026, 10, 24, 18, 0, tzinfo=timezone.utc), "r1",
                        title="Concert BIGBANG dup", status="RISING", wave=3),
            StoredTrend("t-ecco", "T_ECCO", datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc), "r1",
                        title="ECCO", status="RISING", wave=1),
            StoredTrend("t-learjet", "T_LEARJET", datetime(2026, 11, 2, 5, 0, tzinfo=timezone.utc), "r1",
                        title="Tai nạn Learjet 60 ở Florida khiến 9 người chết", status="RISING", wave=1),
            StoredTrend("t-gold", "T_GOLD", datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc), "r1",
                        title="Giá vàng SJC biến động", status="RISING", wave=1),
            StoredTrend("t-junk", "T_JUNK", datetime(2026, 10, 25, 0, 0, tzinfo=timezone.utc), "r1",
                        title="Chuyện linh tinh", status="CANDIDATE", wave=1),
        ]

        report = score_series(labels, [run], trends, table)

        # Core denominator excludes the 2 micro labels (ecco, laos_na_visit).
        self.assertEqual(report["expectations_met"]["labels_scored"], 12)
        # Learjet matches known_extra_events -> NOT counted as FP; gold + junk ARE counted as FP (2).
        self.assertEqual(report["false_positives"]["count"], 2)
        self.assertEqual(report["false_positives"]["extra_valid_events"], 1)
        self.assertEqual(report["negative_control_violations"], ["finance_gold"])
        # Micro events summary captures both labeled (ecco) and extra (learjet_60_florida).
        self.assertEqual(report["micro_events"]["labeled_detected"], ["ecco"])
        self.assertEqual(report["micro_events"]["extra_detected"], ["learjet_60_florida"])
        self.assertEqual(report["micro_events"]["total_detected"], 2)
        self.assertEqual(report["micro_events"]["total_known"], 8)
        # bigbang had trends on 2 topics (max 1) and wave 3 (expected 1..2) -> both lifecycle checks fail.
        bb_checks = {check["check"]: check["met"] for check in report["trends_by_label"]["bigbang"]["checks"]}
        self.assertFalse(bb_checks["duplicate_trends"])
        self.assertFalse(bb_checks["waves"])
        rendered = format_table(report)
        self.assertIn("micro events detected: 2/8", rendered)
        self.assertIn("negative control violations: finance_gold", rendered)


class BenchmarkV3Tests(unittest.TestCase):
    """Covers benchmark-66k-v3: trends per topic, extra events from football and wars, and required facets."""

    def report(self, facets: dict[str, list[str]] | None = None) -> dict:
        """Score one Halloween topic with two trends and one Premier League topic."""

        spec = {f"h{i}": "halloween" for i in range(6)} | {f"n{i}": "noise" for i in range(6)}
        run = RunResult("r1", datetime(2026, 10, 31, 12, 0, tzinfo=timezone.utc), frozenset(spec),
                        {item: "T_H" if item[0] == "h" else "T_PL" for item in spec})
        trends = [StoredTrend("t1", "T_H", run.evaluated_at, "r1", title="Halloween 2026"),
                  StoredTrend("t2", "T_H", run.evaluated_at, "r1", title="Halloween 2026"),
                  StoredTrend("t3", "T_PL", run.evaluated_at, "r1", title="Ngoại hạng Anh 2026/27")]
        return score_series(parse_labels(label_rows(spec)), [run], trends, load_expectations(V3_DIR), facets=facets)

    def test_same_labels_as_v2_with_new_fields(self) -> None:
        v2, v3 = load_expectations(V2_DIR), load_expectations(V3_DIR)
        self.assertEqual((V2_DIR / "labels.jsonl").resolve(), (V3_DIR / "labels.jsonl").resolve())
        for name, entry in v3["trends"].items():
            self.assertNotIn("expected_waves", entry["lifecycle"])
            self.assertEqual(entry["lifecycle"]["expected_trends"], [0, 1] if entry["lifecycle"]["should_open"] == "optional" else [1, 1])
            self.assertEqual((entry["coverage_min"], entry["purity_min"]), (v2["trends"][name]["coverage_min"], v2["trends"][name]["purity_min"]))

    def test_season_is_not_a_false_positive(self) -> None:
        report = self.report()
        season = next(profile for profile in report["stored_trends"] if profile["trend_id"] == "t3")
        self.assertEqual((season["extra_event"], season["noise_share"], season["false_positive"]), ("premier_league_2026_27", None, False))
        self.assertEqual((report["false_positives"]["count"], report["negative_control_violations"]), (0, []))

    def test_two_trends_on_one_topic_fail(self) -> None:
        checks = {check["check"]: check for check in self.report()["trends_by_label"]["halloween"]["checks"]}
        self.assertEqual((checks["trends_per_topic"]["value"], checks["trends_per_topic"]["met"]), (2, False))
        self.assertTrue(checks["duplicate_trends"]["met"])

    def test_facets_are_judged_only_when_the_series_has_them(self) -> None:
        for facets, met in ((None, None), ({}, False), ({"T_H": ["Hóa trang tại phố đi bộ"]}, True)):
            checks = {check["check"]: check["met"] for check in self.report(facets)["trends_by_label"]["halloween"]["checks"]}
            self.assertIs(checks["facets"], met)


if __name__ == "__main__":
    unittest.main()
