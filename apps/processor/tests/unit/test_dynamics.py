"""Unit tests for trend dynamics (v0.5 round 3) and their prompt lines."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.dynamics import DYNAMICS_WINDOWS, trend_dynamics
from trend_processor.processing.signals import Member
from trend_processor.processing.trend_analysis import TrendInput, lifecycle_lines

T = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


class TrendDynamicsTests(unittest.TestCase):
    """Windows, channel spread, seed share, platforms and concentration."""

    def test_answers_the_spread_questions(self) -> None:
        """Counts per window, new channels, first platform, seed share and top-3 share are computed from members."""

        members = [
            Member(T - timedelta(hours=60), "news", "news:vnexpress"),  # before the 8 windows: an already seen channel
            Member(T - timedelta(hours=11), "news", "news:vnexpress"),
            Member(T - timedelta(hours=10), "tiktok", "tiktok:a"),
            Member(T - timedelta(hours=5), "tiktok", "tiktok:a"),
            Member(T - timedelta(hours=4), "tiktok", "tiktok:b"),
            Member(T - timedelta(hours=3), "youtube", "youtube:c"),
            Member(T - timedelta(hours=2), "threads", None),
        ]
        dynamics = trend_dynamics(members, {"news:vnexpress"}, T, 6)
        assert dynamics is not None
        self.assertEqual(dynamics["first_post_at"], T - timedelta(hours=60))
        self.assertEqual(dynamics["first_source"], "news")
        self.assertEqual((dynamics["posts"], dynamics["channels"]), (7, 4))
        windows = dynamics["windows"]
        self.assertEqual(len(windows), DYNAMICS_WINDOWS)
        self.assertEqual(windows[-1]["start"], T - timedelta(hours=6))
        self.assertEqual([w["posts"] for w in windows[-2:]], [2, 4])
        self.assertEqual([w["new_channels"] for w in windows[-2:]], [1, 2])
        self.assertAlmostEqual(dynamics["outside_seed_share"], 4 / 6)
        self.assertEqual(dynamics["source_shares"]["tiktok"], 3 / 7)
        self.assertEqual(dynamics["top_channels"][:2], [{"channel": "news:vnexpress", "posts": 2}, {"channel": "tiktok:a", "posts": 2}])
        self.assertAlmostEqual(dynamics["top_channels_share"], 5 / 6)
        self.assertIsNone(dynamics["engagement_change"])

    def test_unknown_channels_are_null_not_zero(self) -> None:
        """Without any known channel, shares that depend on channels are None."""

        dynamics = trend_dynamics([Member(T - timedelta(hours=1), "news", None)], set(), T, 6)
        assert dynamics is not None
        self.assertIsNone(dynamics["outside_seed_share"])
        self.assertIsNone(dynamics["top_channels_share"])
        self.assertIsNone(trend_dynamics([], set(), T, 6))

    def test_naive_times_are_utc(self) -> None:
        """MongoDB may return naive datetimes; they count as UTC."""

        dynamics = trend_dynamics([Member((T - timedelta(hours=1)).replace(tzinfo=None), "news", "n")], set(), T, 6)
        assert dynamics is not None
        self.assertEqual(dynamics["windows"][-1]["posts"], 1)


class LifecycleLinesTests(unittest.TestCase):
    """The prompt describes waves and spread when present and nothing otherwise."""

    def trend(self, **fields) -> TrendInput:
        """Build a minimal trend input."""

        return TrendInput(trend_id="t", topic_name="Olympia", topic_summary=None, topic_scope="EVENT", keywords=[], status="REVIVED",
                          created_at=T, detection=None, sources={}, posts=[], **fields)

    def test_lines(self) -> None:
        """Waves, windows, platforms and concentration appear in order."""

        dynamics = trend_dynamics([Member(T - timedelta(hours=1), "tiktok", "tiktok:a")], set(), T, 6)
        lines = lifecycle_lines(self.trend(wave=2, waves=[{"wave": 1, "started_at": T - timedelta(days=3), "peak_at": T - timedelta(days=2)},
                                                          {"wave": 2, "started_at": T - timedelta(hours=5), "peak_at": None}], dynamics=dynamics))
        self.assertTrue(lines[0].startswith("Waves (current wave 2): wave 1: started 2026-10-29 12:00 UTC"))
        self.assertIn("peaked unknown", lines[0])
        self.assertTrue(lines[1].endswith("0, 0, 0, 0, 0, 0, 0, 1"))
        self.assertIn("tiktok 100%", lines[2])
        self.assertEqual(lines[3], "Top 3 channels hold 100% of posts across 1 channels")
        self.assertEqual(lifecycle_lines(self.trend()), [])


if __name__ == "__main__":
    unittest.main()
