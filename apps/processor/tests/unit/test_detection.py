"""Trend detection by seasonal baseline and Poisson z-score."""

from __future__ import annotations

import math
import unittest
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from trend_processor.processing.detection import (
    detect,
    detect_windows,
    expected_count,
    seasonal_indexes,
    window_counts,
    window_totals,
)
from trend_processor.processing.signals import Member
from trend_processor.worker.schemas import DetectionParameters

T = datetime(2026, 11, 1, 6, tzinfo=timezone.utc)
HOUR = timedelta(hours=1)
LONG_AGO = T - timedelta(days=30)


def posts(count: int, *, days_back: int = 0, channels: int = 5, source: str = "threads") -> list[Member]:
    """Return `count` members published inside the current 6-hour slot `days_back` days before T, spread over channels."""

    end = T - timedelta(days=days_back)
    return [Member(end - HOUR * (1 + index % 5) / 2, source, f"{source}:c{index % channels}") for index in range(count)]


def counts_params(**changes: object) -> DetectionParameters:
    """Return detection parameters comparing raw counts."""

    return DetectionParameters.model_validate({"baseline_mode": "count", **changes})


class WindowTests(unittest.TestCase):
    """Seasonal windows sit exactly one day apart."""

    def test_seasonal_indexes(self) -> None:
        """6-hour windows: the same slot is 4, 8 and 12 windows back."""

        self.assertEqual(seasonal_indexes(6, 3), [4, 8, 12])
        self.assertEqual(seasonal_indexes(1, 2), [24, 48])

    def test_window_counts_respect_boundaries(self) -> None:
        """Window k holds posts 6k to 6(k+1) hours before T, the older edge included (as `window_index`)."""

        published = [T, T - 6 * HOUR, T - 6 * HOUR - timedelta(seconds=1), T - 24 * HOUR, T - 24 * HOUR - timedelta(seconds=1)]
        self.assertEqual(window_counts(published, T, 6 * HOUR, [0, 1, 3, 4]), [2, 1, 1, 1])


class ExpectedCountTests(unittest.TestCase):
    """Median baselines, by count or by share of collection."""

    def test_count_mode_takes_the_median(self) -> None:
        """One unusual day does not move the median."""

        self.assertEqual(expected_count([10, 300, 12], None, "count"), 12.0)

    def test_share_mode_scales_with_collection_volume(self) -> None:
        """A topic holding 2% of collection every day expects 2% of today's larger collection."""

        self.assertAlmostEqual(expected_count([20, 10, 5], [2000, 1000, 500, 250], "share"), 40.0)

    def test_share_mode_needs_totals(self) -> None:
        """Missing, empty, or too-thin baseline totals cannot form a reliable share."""

        self.assertIsNone(expected_count([1, 1, 1], None, "share"))
        self.assertIsNone(expected_count([1, 1, 1], [100, 50, 0, 50], "share"))
        self.assertIsNone(expected_count([1, 1, 1], [100, 50, 49, 50], "share", min_total=50))
        self.assertAlmostEqual(expected_count([1, 1, 1], [100, 50, 50, 50], "share", min_total=50), 2.0)


class DetectTests(unittest.TestCase):
    """Decisions on the plan's worked examples and every gate."""

    def test_daily_rhythm_is_not_a_trend(self) -> None:
        """Gold price: 40 posts this morning, about 40 every morning; the night before does not matter."""

        members = posts(40) + posts(38, days_back=1) + posts(42, days_back=2) + posts(41, days_back=3) + [
            Member(T - 8 * HOUR, "news", "news:a")] * 10
        result = detect(members, evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual(result.decision, "FALSE")
        self.assertEqual(result.expected, 41.0)
        self.assertAlmostEqual(result.z, (40 - 41) / math.sqrt(42))
        self.assertEqual(result.reasons, ["BELOW_THRESHOLD"])

    def test_event_is_a_trend(self) -> None:
        """Olympia final: 120 posts against about 10 at this hour on earlier days."""

        members = posts(120, channels=40) + posts(8, days_back=1) + posts(10, days_back=2) + posts(12, days_back=3)
        result = detect(members, evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual(result.decision, "TRUE")
        self.assertAlmostEqual(result.z, 110 / math.sqrt(11))
        self.assertEqual(result.baseline_windows, [8, 10, 12])
        self.assertEqual(result.channels, 40)

    def test_new_topic_with_zero_baseline(self) -> None:
        """A brand-new topic: 12 posts against an observed zero baseline."""

        result = detect(posts(12), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual(result.decision, "TRUE")
        self.assertEqual(result.z, 12.0)

    def test_missing_coverage_is_unknown(self) -> None:
        """Collection started yesterday: the 2- and 3-day slots are unobservable, so no decision."""

        result = detect(posts(120), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=T - 30 * HOUR)
        self.assertEqual(result.decision, "UNKNOWN")
        self.assertIsNone(result.z)
        self.assertEqual(result.baseline_windows, [0, None, None])
        self.assertIn("BASELINE_UNOBSERVED", result.reasons)

    def test_failed_gate_beats_unknown_coverage(self) -> None:
        """Too few posts is FALSE even when the baseline cannot be observed."""

        result = detect(posts(3), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=T)
        self.assertEqual(result.decision, "FALSE")
        self.assertIn("TOO_FEW_ITEMS", result.reasons)

    def test_gates(self) -> None:
        """Volume, channels and the LLM flag each block a large surprise."""

        surge = posts(50, channels=1)
        one_channel = detect(surge, evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual((one_channel.decision, one_channel.reasons), ("FALSE", ["TOO_FEW_CHANNELS"]))
        self.assertEqual(one_channel.spread, 0.0)
        flagged = detect(posts(50), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO, flagged=True)
        self.assertEqual((flagged.decision, flagged.reasons), ("FALSE", ["FLAGGED_INCOHERENT"]))
        unanalyzed = detect(posts(50), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO, flagged=None)
        self.assertEqual(unanalyzed.decision, "TRUE")
        small = detect(posts(8), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual((small.decision, small.reasons), ("FALSE", ["TOO_FEW_ITEMS"]))

    def test_general_scope(self) -> None:
        """GENERAL topics open as before, never open, or need the higher GENERAL threshold; other scopes are untouched."""

        surge = posts(12)  # z = 12 against an empty baseline
        def run(scope: str | None, **changes: object):
            return detect(surge, evaluated_at=T, window_hours=6, params=counts_params(**changes), coverage_start=LONG_AGO, scope=scope)

        self.assertEqual(run("GENERAL", general_scope="allow").decision, "TRUE")
        blocked = run("GENERAL")
        self.assertEqual((blocked.decision, blocked.reasons, blocked.gates["scope"]), ("FALSE", ["GENERAL_SCOPE"], "FALSE"))
        raised = run("GENERAL", general_scope="raise", general_z_threshold=20.0)
        self.assertEqual((raised.decision, raised.reasons, raised.gates["scope"]), ("FALSE", ["BELOW_GENERAL_THRESHOLD"], "TRUE"))
        self.assertEqual(run("GENERAL", general_scope="raise", general_z_threshold=10.0).decision, "TRUE")
        self.assertEqual(run("GENERAL", general_scope="raise", general_z_threshold=2.0, z_threshold=15.0).reasons, ["BELOW_THRESHOLD"],
                         "the usual threshold still applies when it is the higher one")
        for scope in ("EVENT", None):
            for mode in ("block", "raise"):
                result = run(scope, general_scope=mode, general_z_threshold=20.0)
                self.assertEqual((result.decision, result.gates["scope"]), ("TRUE", "TRUE"), f"{scope} under {mode}")

    def test_unknown_authors_leave_channels_undecided(self) -> None:
        """Two known channels plus anonymous posts might be three channels."""

        members = posts(10, channels=2) + [Member(T - HOUR, "threads", None)] * 5
        result = detect(members, evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual(result.decision, "UNKNOWN")
        self.assertEqual(result.reasons, ["CHANNELS_UNKNOWN"])

    def test_share_mode_cancels_collection_growth(self) -> None:
        """Collection doubled every day; a topic that doubled with it is not a trend, in count mode it would be."""

        members = posts(80) + posts(40, days_back=1) + posts(20, days_back=2) + posts(10, days_back=3)
        totals = [8000, 4000, 2000, 1000]
        share = detect(members, evaluated_at=T, window_hours=6, params=DetectionParameters(), totals=totals)
        self.assertEqual(share.decision, "FALSE")
        self.assertAlmostEqual(share.expected, 80.0)
        count = detect(members, evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO)
        self.assertEqual(count.decision, "TRUE")
        gap = detect(members, evaluated_at=T, window_hours=6, params=DetectionParameters(), totals=[8000, 4000, 0, 1000])
        self.assertEqual((gap.decision, gap.reasons), ("UNKNOWN", ["BASELINE_UNOBSERVED"]))
        self.assertEqual(gap.baseline_windows, [40, None, 10])

    def test_published_volume_gates_baseline_without_waiting_for_collection_days(self) -> None:
        """Day-1 backfill works immediately once every baseline slot meets min_baseline_total; thin slots stay UNKNOWN."""

        members = posts(80, channels=20) + posts(5, days_back=1) + posts(6, days_back=2) + posts(4, days_back=3)
        # Scraper just started at T (coverage_start=T), yet published posts cover all 3 baseline slots cleanly.
        ready = detect(members, evaluated_at=T, window_hours=6, params=DetectionParameters(), coverage_start=T,
                       totals=[1000, 300, 250, 200])
        self.assertEqual(ready.decision, "TRUE")
        self.assertEqual(ready.gates["coverage"], "TRUE")
        thin = detect(members, evaluated_at=T, window_hours=6, params=DetectionParameters(), coverage_start=LONG_AGO,
                      totals=[1000, 300, 12, 200])
        self.assertEqual((thin.decision, thin.reasons), ("UNKNOWN", ["BASELINE_THIN"]))
        self.assertEqual(thin.baseline_windows, [5, None, 4])

    def test_threshold_is_inclusive(self) -> None:
        """z exactly at the threshold is detected."""

        members = posts(13) + posts(3, days_back=1) + posts(3, days_back=2) + posts(3, days_back=3)
        result = detect(members, evaluated_at=T, window_hours=6, params=counts_params(z_threshold=5.0), coverage_start=LONG_AGO)
        self.assertAlmostEqual(result.z, 5.0)
        self.assertEqual(result.decision, "TRUE")

    def test_document_form(self) -> None:
        """The stored form carries every field the dashboard shows (without the retired score)."""

        stored = detect(posts(12), evaluated_at=T, window_hours=6, params=counts_params(), coverage_start=LONG_AGO).to_document()
        self.assertEqual(set(stored), {"decision", "z", "items", "expected", "baseline_windows", "channels", "spread", "gates",
                                       "reasons", "window_hours", "sources_count", "dominant_source_share"})


def daily(per_window: list[int], days_back: int, channels: int = 8) -> list[Member]:
    """Members of one day `days_back` days before T: `per_window[k]` posts in the k-th 6-hour window back from that day's T."""

    end = T - timedelta(days=days_back)
    return [Member(end - HOUR * (6 * window + 1 + index % 4), "threads", f"threads:c{index % channels}")
            for window, count in enumerate(per_window) for index in range(count)]


class WindowCombinationTests(unittest.TestCase):
    """Several window lengths: any detecting window wins."""

    def test_slow_build_needs_the_daily_window(self) -> None:
        """A subject growing about 1.5x a day: no 6-hour window stands out, the 24-hour count does."""

        members = (daily([12, 12, 12, 12], 0) + daily([8, 8, 8, 8], 1) + daily([5, 5, 5, 5], 2) + daily([3, 3, 3, 3], 3)
                   + daily([2, 2, 2, 2], 4) + daily([2, 2, 2, 2], 5) + daily([2, 2, 2, 2], 6))
        six = detect_windows(members, evaluated_at=T, trend_window_hours=6, params=counts_params(z_threshold=4.0), coverage_start=LONG_AGO)
        self.assertEqual(six.decision, "FALSE")
        both = detect_windows(members, evaluated_at=T, trend_window_hours=6, coverage_start=LONG_AGO,
                              params=counts_params(z_threshold=4.0, windows_hours=(6, 24)))
        self.assertEqual((both.decision, both.window_hours), ("TRUE", 24))
        self.assertEqual(both.items, 48)
        self.assertEqual(both.baseline_windows, [32, 20, 12])

    def test_burst_is_caught_by_the_short_window(self) -> None:
        """A sudden burst in the last 6 hours wins on the 6-hour window with the larger z."""

        members = posts(120, channels=40) + posts(8, days_back=1) + posts(10, days_back=2) + posts(12, days_back=3)
        result = detect_windows(members, evaluated_at=T, trend_window_hours=6, params=counts_params(windows_hours=(6, 24)),
                                coverage_start=LONG_AGO)
        self.assertEqual((result.decision, result.window_hours), ("TRUE", 6))

    def test_share_totals_per_window(self) -> None:
        """Totals are counted for the current window and the same window on earlier days."""

        published = [T - HOUR, T - 25 * HOUR, T - 49 * HOUR, T - 73 * HOUR, T - 7 * HOUR]
        self.assertEqual(window_totals(published, T, 6, 3), [1, 1, 1, 1])
        self.assertEqual(window_totals(published, T, 24, 3), [2, 1, 1, 1])
        result = detect_windows(posts(30), evaluated_at=T, trend_window_hours=6, params=DetectionParameters(windows_hours=(6, 24)),
                                totals={6: [100, 0, 100, 100], 24: [400, 0, 400, 400]})
        self.assertEqual((result.decision, result.reasons), ("UNKNOWN", ["BASELINE_UNOBSERVED"]))


class ParameterTests(unittest.TestCase):
    """Detection parameters are closed and bounded."""

    def test_defaults_are_the_backtest_values(self) -> None:
        """Values chosen by the 2026-11-19 backtest and the v0.3.9 published-volume floor."""

        params = DetectionParameters()
        self.assertEqual((params.z_threshold, params.min_items, params.min_channels, params.baseline_days, params.min_baseline_total),
                         (6.0, 10, 3, 3, 50))

    def test_rejects_invalid_values(self) -> None:
        """Unknown modes and non-positive thresholds fail loudly."""

        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"baseline_mode": "hourly"})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"z_threshold": 0})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"min_baseline_total": 0})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"windows_hours": [5]})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"windows_hours": [6, 6]})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"general_scope": "ignore"})
        with self.assertRaises(ValidationError):
            DetectionParameters.model_validate({"general_z_threshold": 0})

    def test_runs_without_general_scope_take_the_v04_default(self) -> None:
        """Parameters stored before v0.4 have no GENERAL fields and get the chosen default: GENERAL is blocked."""

        stored = {"z_threshold": 6.0, "min_items": 10, "min_channels": 3, "baseline_days": 3, "min_baseline_total": 50, "baseline_mode": "share"}
        params = DetectionParameters.model_validate(stored)
        self.assertEqual((params.general_scope, params.general_z_threshold), ("block", 10.0))

    def test_news_social_resonance_gate_dampens_syndicated_news_without_social(self) -> None:
        """News-dominated spikes without social resonance need extra z; >= min_social_items exempts them (ADR-0055)."""

        params = DetectionParameters(
            z_threshold=6.0, min_items=10, min_channels=3, baseline_days=3, baseline_mode="count",
            news_dominant_share=0.70, news_dominant_min_social_items=3, news_dominant_z_bonus=3.0,
        )
        # 10 news + 1 facebook (news share 91%, social=1 < 3): expected=1 -> z=(11-1)/sqrt(2)=7.07 < 9.0 -> blocked.
        news_heavy = [
            *(Member(T - timedelta(hours=1), "news", f"news:p{i}") for i in range(10)),
            Member(T - timedelta(hours=1), "facebook", "fb:1"),
            Member(T - timedelta(days=1, hours=1), "news", "news:p0"),
            Member(T - timedelta(days=2, hours=1), "news", "news:p0"),
            Member(T - timedelta(days=3, hours=1), "news", "news:p0"),
        ]
        blocked = detect(news_heavy, evaluated_at=T, window_hours=6, params=params, coverage_start=T - timedelta(days=5))
        self.assertEqual((blocked.decision, blocked.reasons), ("FALSE", ["BELOW_NEWS_SOCIAL_THRESHOLD"]))

        # Adding 2 more social posts (8 news + 3 social -> news share 73%, social=3 >= 3) exempts the topic.
        with_social = [
            *(Member(T - timedelta(hours=1), "news", f"news:p{i}") for i in range(8)),
            Member(T - timedelta(hours=1), "facebook", "fb:1"),
            Member(T - timedelta(hours=1), "tiktok", "tt:1"),
            Member(T - timedelta(hours=1), "threads", "th:1"),
            Member(T - timedelta(days=1, hours=1), "news", "news:p0"),
            Member(T - timedelta(days=2, hours=1), "news", "news:p0"),
            Member(T - timedelta(days=3, hours=1), "news", "news:p0"),
        ]
        opened = detect(with_social, evaluated_at=T, window_hours=6, params=params, coverage_start=T - timedelta(days=5))
        self.assertEqual((opened.decision, opened.reasons), ("TRUE", ["ABOVE_THRESHOLD"]))


if __name__ == "__main__":
    unittest.main()
