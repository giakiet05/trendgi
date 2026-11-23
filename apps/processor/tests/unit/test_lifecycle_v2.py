"""Lifecycle v2 (ADR-0019): trend status on the 24-hour share against the pre-trend share."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.lifecycle import (
    LifecycleState,
    next_trend_state,
    open_trend,
)
from trend_processor.processing.signals import lifecycle_shares, share_between
from trend_processor.worker.schemas import LifecycleParameters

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

    def test_open_rise_peak_fall_end(self) -> None:
        """CANDIDATE -> RISING -> PEAKED -> FALLING -> ENDED; the end level uses the wave peak when pre-trend is 0."""

        states = walk([0.05, 0.10, 0.20, 0.18, 0.12, 0.05, 0.02])
        self.assertEqual([state.status for state in states], ["CANDIDATE", "RISING", "RISING", "PEAKED", "FALLING", "FALLING", "ENDED"])
        self.assertEqual(states[-1].peak_share, 0.20)
        self.assertEqual(states[-1].ended_at, at(36))
        self.assertEqual(states[-1].waves[0].peak_at, at(12))

    def test_end_level_uses_pre_trend_share(self) -> None:
        """A topic with a high pre-trend share ends at twice that share."""

        states = walk([0.10, 0.30, 0.15, 0.11], pre=0.06)
        self.assertEqual(states[-1].status, "ENDED")

    def test_daily_cycle_does_not_flap(self) -> None:
        """Small swings under the dip ratio keep the trend PEAKED instead of falling and rising again."""

        states = walk([0.05, 0.20, 0.17, 0.19, 0.16, 0.18])
        self.assertEqual([state.status for state in states[2:]], ["PEAKED"] * 4)

    def test_candidate_dismissed_after_a_day(self) -> None:
        """A candidate that never grows is dismissed after candidate_max_hours."""

        states = walk([0.05, 0.05, 0.04, 0.04, 0.03])
        self.assertEqual([state.status for state in states], ["CANDIDATE"] * 4 + ["DISMISSED"])

    def test_next_wave_from_falling(self) -> None:
        """A rise to rise_ratio x the dip starts wave 2 on the same trend."""

        states = walk([0.05, 0.20, 0.10, 0.08, 0.13])
        self.assertEqual(states[-1].status, "RISING")
        self.assertEqual(states[-1].wave, 2)
        self.assertEqual([wave.wave for wave in states[-1].waves], [1, 2])

    def test_next_wave_from_ended_within_revive_days(self) -> None:
        """An ended trend heats up again within revive_days as the next wave, not a new trend."""

        state = walk([0.05, 0.20, 0.10, 0.02])[-1]
        self.assertEqual(state.status, "ENDED")
        quiet, _ = next_trend_state(state, 0.01, at(30), PARAMS)
        revived, reasons = next_trend_state(quiet, 0.06, at(36), PARAMS)
        self.assertEqual((revived.status, revived.wave, revived.ended_at), ("RISING", 2, None))
        self.assertIn("REVIVED", reasons)

    def test_ended_stays_ended_after_revive_days(self) -> None:
        """After revive_days an ended trend no longer revives; the step opens a new trend instead."""

        state = walk([0.05, 0.20, 0.10, 0.02])[-1]
        late, _ = next_trend_state(state, 0.10, at(18) + timedelta(days=8), PARAMS, opens=True)
        self.assertEqual(late.status, "ENDED")

    def test_detection_revives_ended_trend(self) -> None:
        """Within revive_days, detection opening the topic again revives the trend even without a 1.5x rise."""

        state = walk([0.05, 0.20, 0.10, 0.02])[-1]
        revived, _ = next_trend_state(state, 0.04, at(24), PARAMS, opens=True)
        self.assertEqual((revived.status, revived.wave), ("RISING", 2))

    def test_document_round_trip(self) -> None:
        """A state survives storage; a trend without v2 fields reads as None."""

        state = walk([0.05, 0.20, 0.10, 0.08, 0.13])[-1]
        self.assertEqual(LifecycleState.from_document(state.to_document()), state)
        self.assertIsNone(LifecycleState.from_document({"status": "RISING"}))

    def test_closed_status_cannot_advance(self) -> None:
        """DISMISSED and ARCHIVED are final."""

        state = walk([0.05, 0.05, 0.04, 0.04, 0.03])[-1]
        with self.assertRaises(ValueError):
            next_trend_state(state, 0.5, at(30), PARAMS)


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
