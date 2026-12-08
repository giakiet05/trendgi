"""Lifecycle v2 (ADR-0019): trend status on the 24-hour share against the pre-trend share."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.detection import detect_windows
from trend_processor.processing.lifecycle import (
    LifecycleState,
    effective_end_level,
    next_trend_state,
    normalize_trend_status,
    open_trend,
)
from trend_processor.processing.signals import Member, lifecycle_shares, share_between
from trend_processor.worker.schemas import DetectionParameters, LifecycleParameters

T0 = datetime(2026, 10, 22, tzinfo=timezone.utc)
PARAMS = LifecycleParameters(min_items_enough_data=10, min_channels_spread=3, change_ratio=1.5, stable_observations=3,
                             falling_windows_to_end=2, mode="v2")


def at(hours: int) -> datetime:
    """Return T0 plus `hours`."""

    return T0 + timedelta(hours=hours)


def walk(shares: list[float], *, pre: float = 0.0, opens_at: set[int] = frozenset()) -> list[LifecycleState]:
    """Open a trend at the first share and advance it every 6 hours through the others."""

    states = [open_trend(T0, shares[0], pre)]
    for index, share in enumerate(shares[1:], start=1):
        state, _ = next_trend_state(states[-1], share, at(6 * index), PARAMS, opens=index in opens_at)
        states.append(state)
    return states


class TransitionTests(unittest.TestCase):
    """Every row of the ADR-0019 transition table."""

    def test_open_rise_stable_fall_end(self) -> None:
        """CANDIDATE -> RISING -> STABLE -> FALLING -> ENDED; ending requires end_confirm_runs consecutive runs."""

        # peak = 0.20 -> dip = 0.134, end_level = 0.08 * 0.20 = 0.016.
        states = walk([0.05, 0.10, 0.20, 0.18, 0.12, 0.05, 0.01, 0.01])
        self.assertEqual([state.status for state in states],
                         ["CANDIDATE", "RISING", "RISING", "STABLE", "FALLING", "FALLING", "FALLING", "ENDED"])
        self.assertEqual(states[-2].below_end_streak, 1)
        self.assertEqual(states[-1].below_end_streak, 2)
        self.assertEqual(states[-1].peak_share, 0.20)
        self.assertEqual(states[-1].ended_at, at(42))
        self.assertEqual(states[-1].waves[0].peak_at, at(12))

    def test_end_level_uses_pre_trend_share_and_caps_below_dip(self) -> None:
        """A high pre-trend share raises end_level, capped at half the dip threshold so FALLING never dies instantly."""

        # pre = 0.06, peak = 0.30 -> raw = 1.25 * 0.06 = 0.075 <= 0.5 * 0.67 * 0.30 = 0.1005.
        states = walk([0.10, 0.30, 0.15, 0.07, 0.06], pre=0.06)
        self.assertEqual([state.status for state in states], ["CANDIDATE", "RISING", "FALLING", "FALLING", "ENDED"])
        # When pre-trend is very high relative to peak, cap keeps end_level at 0.5 * dip_ratio * peak.
        capped = effective_end_level(pre_trend_share=0.06, peak_share=0.15, params=PARAMS)
        self.assertAlmostEqual(capped, 0.5 * PARAMS.dip_ratio * 0.15)

    def test_single_dip_below_end_level_does_not_end_trend(self) -> None:
        """One noisy run (e.g. share = 0.0 from a clustering miss) confirms once then resets when share recovers."""

        states = walk([0.05, 0.20, 0.10, 0.0, 0.05])
        self.assertEqual([state.status for state in states], ["CANDIDATE", "RISING", "FALLING", "FALLING", "FALLING"])
        self.assertEqual(states[3].below_end_streak, 1)
        self.assertEqual(states[4].below_end_streak, 0)

    def test_daily_cycle_does_not_flap(self) -> None:
        """Small swings under the dip ratio keep the trend STABLE instead of falling and rising again."""

        states = walk([0.05, 0.20, 0.17, 0.19, 0.16, 0.18])
        self.assertEqual([state.status for state in states[2:]], ["STABLE"] * 4)

    def test_candidate_dismissed_after_a_day_when_decaying(self) -> None:
        """A candidate that decays below dip_ratio * peak without growing is dismissed after candidate_max_hours."""

        states = walk([0.05, 0.04, 0.035, 0.03, 0.02])
        self.assertEqual([state.status for state in states], ["CANDIDATE"] * 4 + ["DISMISSED"])

    def test_candidate_promotes_to_stable_when_holding_high(self) -> None:
        """A candidate that opened near its peak and holds above dip_ratio * peak promotes to STABLE instead of DISMISSED."""

        states = walk([0.10, 0.095, 0.09, 0.085, 0.08])
        self.assertEqual([state.status for state in states], ["CANDIDATE"] * 4 + ["STABLE"])
        confirmed_early = walk([0.10, 0.09], opens_at={1})
        self.assertEqual([state.status for state in confirmed_early], ["CANDIDATE", "STABLE"])

    def test_legacy_peaked_status_normalizes_to_stable(self) -> None:
        """Documents stored with legacy PEAKED status advance seamlessly as STABLE."""

        self.assertEqual(normalize_trend_status("PEAKED"), "STABLE")
        legacy_doc = open_trend(T0, 0.20, 0.01).to_document()
        legacy_doc["status"] = "PEAKED"
        loaded = LifecycleState.from_document(legacy_doc)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.status, "STABLE")
        advanced, _ = next_trend_state(loaded, 0.18, at(6), PARAMS)
        self.assertEqual(advanced.status, "STABLE")

    def test_next_wave_from_falling(self) -> None:
        """A rise to rise_ratio x the dip starts wave 2 on the same trend."""

        states = walk([0.05, 0.20, 0.10, 0.08, 0.13])
        self.assertEqual(states[-1].status, "RISING")
        self.assertEqual(states[-1].wave, 2)
        self.assertEqual([wave.wave for wave in states[-1].waves], [1, 2])

    def test_next_wave_from_ended_within_revive_days(self) -> None:
        """An ended trend heats up again within revive_days as the next wave, not a new trend."""

        state = walk([0.05, 0.20, 0.10, 0.01, 0.01])[-1]
        self.assertEqual(state.status, "ENDED")
        quiet, _ = next_trend_state(state, 0.005, at(30), PARAMS)
        revived, reasons = next_trend_state(quiet, 0.06, at(36), PARAMS)
        self.assertEqual((revived.status, revived.wave, revived.ended_at), ("RISING", 2, None))
        self.assertIn("REVIVED", reasons)

    def test_ended_stays_ended_after_revive_days(self) -> None:
        """After revive_days an ended trend no longer revives; the step opens a new trend instead."""

        state = walk([0.05, 0.20, 0.10, 0.01, 0.01])[-1]
        late, _ = next_trend_state(state, 0.10, at(24) + timedelta(days=8), PARAMS, opens=True)
        self.assertEqual(late.status, "ENDED")

    def test_detection_revives_ended_trend(self) -> None:
        """Within revive_days, detection opening the topic again revives the trend even without a 1.5x rise."""

        state = walk([0.05, 0.20, 0.10, 0.01, 0.01])[-1]
        revived, _ = next_trend_state(state, 0.04, at(30), PARAMS, opens=True)
        self.assertEqual((revived.status, revived.wave), ("RISING", 2))

    def test_document_round_trip(self) -> None:
        """A state survives storage; a trend without v2 fields reads as None."""

        state = walk([0.05, 0.20, 0.10, 0.08, 0.13])[-1]
        self.assertEqual(LifecycleState.from_document(state.to_document()), state)
        self.assertIsNone(LifecycleState.from_document({"status": "RISING"}))

    def test_closed_status_cannot_advance(self) -> None:
        """DISMISSED and ARCHIVED are final."""

        state = walk([0.05, 0.04, 0.035, 0.03, 0.02])[-1]
        with self.assertRaises(ValueError):
            next_trend_state(state, 0.5, at(30), PARAMS)


class SustainedEventDetectionTests(unittest.TestCase):
    """Sustained-event gate for large multi-day EVENT topics with self-poisoned baselines."""

    def _members(self, count: int, channels: int) -> list[Member]:
        """Build `count` members spread across `channels` within the last 24h."""

        return [Member(published_at=T0 - timedelta(minutes=10 * (i + 1)), source="news",
                       channel=f"ch-{i % channels}") for i in range(count)]

    def test_opens_large_event_despite_low_z(self) -> None:
        """A large EVENT topic with 45 posts across 12 channels opens via SUSTAINED_EVENT even when z < 6."""

        params = DetectionParameters()
        members = self._members(45, 12) + [Member(published_at=T0 - timedelta(days=d, hours=1), source="news", channel="ch-0")
                                           for d in (1, 2, 3) for _ in range(15)]
        totals = {6: [200, 200, 200, 200]}
        det = detect_windows(members, evaluated_at=T0, trend_window_hours=6, params=params, totals=totals,
                             flagged=False, scope="EVENT")
        self.assertEqual(det.decision, "TRUE")
        self.assertEqual(det.reasons, ["SUSTAINED_EVENT"])
        self.assertEqual(det.window_hours, 24)

    def test_blocks_small_event_or_general_or_flagged(self) -> None:
        """Small EVENT topics, GENERAL topics, and flagged topics never trigger SUSTAINED_EVENT."""

        params = DetectionParameters()
        totals = {6: [200, 200, 200, 200]}
        small = detect_windows(self._members(20, 8), evaluated_at=T0, trend_window_hours=6, params=params,
                               totals=totals, flagged=False, scope="EVENT")
        self.assertNotEqual(small.reasons, ["SUSTAINED_EVENT"])
        general = detect_windows(self._members(60, 15), evaluated_at=T0, trend_window_hours=6, params=params,
                                 totals=totals, flagged=False, scope="GENERAL")
        self.assertEqual(general.decision, "FALSE")
        flagged = detect_windows(self._members(60, 15), evaluated_at=T0, trend_window_hours=6, params=params,
                                 totals=totals, flagged=True, scope="EVENT")
        self.assertEqual(flagged.decision, "FALSE")


class ShareTests(unittest.TestCase):
    """24-hour and pre-trend shares."""

    def test_shares(self) -> None:
        """The last day and the three days before it are separate periods."""

        topic = [at(-1), at(-2), at(-30)]
        everything = topic + [at(-3), at(-40), at(-50), at(-100)]
        self.assertEqual(lifecycle_shares(topic, everything, T0), (2 / 3, 1 / 3))
        self.assertEqual(share_between(topic, everything, at(-200), at(-150)), 0.0)

    def test_old_snapshots_default_to_v1(self) -> None:
        """Lifecycle parameters without `mode` keep the v1 rules."""

        params = LifecycleParameters(min_items_enough_data=10, min_channels_spread=3, change_ratio=1.5, stable_observations=3,
                                     falling_windows_to_end=2)
        self.assertEqual(params.mode, "v1")


if __name__ == "__main__":
    unittest.main()
