"""Unit tests for trend dynamics (v0.5 round 3) and their prompt lines."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.dynamics import (
    DYNAMICS_WINDOWS,
    empty_trend_dynamics,
    engagement_summary,
    trend_dynamics,
)
from trend_processor.processing.signals import Member, TopicSignals
from trend_processor.processing.trend_analysis import TrendInput, lifecycle_lines
from trend_processor.steps.evaluate_trends import _score_fields
from trend_processor.storage.observations import (
    ItemMetrics,
    latest_interactions,
    latest_metrics,
)
from trend_processor.worker.schemas import ScoreParameters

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

    def test_empty_trend_dynamics_builds_zero_windows(self) -> None:
        """An open trend with no members in a run gets zero-filled windows so 24h posts report 0 instead of null."""

        dynamics = empty_trend_dynamics(T, 6)
        assert dynamics is not None
        self.assertEqual(dynamics["posts"], 0)
        self.assertEqual(dynamics["channels"], 0)
        self.assertIsNone(dynamics["first_post_at"])
        self.assertEqual(len(dynamics["windows"]), DYNAMICS_WINDOWS)
        self.assertTrue(all(w["posts"] == 0 and w["channels"] == 0 for w in dynamics["windows"]))
        self.assertIsNone(empty_trend_dynamics(T, 0))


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


class _FakeCollection:
    """In-memory collection stub implementing `find` for `latest_metrics` tests."""

    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        wanted = set(query["content_item_id"]["$in"])
        return [row for row in self._rows if row["content_item_id"] in wanted and row.get("metrics") is not None]


class EngagementSummaryTests(unittest.TestCase):
    """Per-platform engagement totals, News-only handling, top-5 ranking and score weights (plan v0.9.8 3.1, 3.3)."""

    def test_aggregates_per_platform_and_ranks_top_posts(self) -> None:
        """Totals exclude views from interactions, keep News as None, and rank top 5 by interactions."""

        members = [
            Member(T - timedelta(hours=1), "news", "news:vnexpress", interactions=None, document_id="doc-news", views=None),
            Member(T - timedelta(hours=1), "tiktok", "tiktok:a", interactions=120.0, document_id="doc-tt-1", views=50000),
            Member(T - timedelta(hours=1), "tiktok", "tiktok:b", interactions=80.0, document_id="doc-tt-2", views=90000),
            Member(T - timedelta(hours=1), "youtube", "youtube:c", interactions=300.0, document_id="doc-yt-1", views=15000),
            Member(T - timedelta(hours=1), "threads", "threads:d", interactions=45.0, document_id="doc-th-1", views=None),
            Member(T - timedelta(hours=1), "facebook", "fb:e", interactions=200.0, document_id="doc-fb-1", views=4000),
            Member(T - timedelta(hours=1), "facebook", "fb:f", interactions=10.0, document_id="doc-fb-2", views=1000),
        ]
        summary = engagement_summary(members)
        assert summary is not None
        self.assertEqual(summary["posts_total"], 7)
        self.assertEqual(summary["posts_with_metrics"], 6)
        self.assertEqual(summary["interactions_total"], 755)
        self.assertEqual(summary["views_total"], 160000)
        self.assertEqual(summary["by_source"]["news"], {"posts": 1, "posts_with_metrics": 0, "views": None, "interactions": None})
        self.assertEqual(summary["by_source"]["threads"], {"posts": 1, "posts_with_metrics": 1, "views": None, "interactions": 45})
        self.assertEqual(summary["by_source"]["tiktok"], {"posts": 2, "posts_with_metrics": 2, "views": 140000, "interactions": 200})
        self.assertEqual(summary["top_document_ids"], ["doc-yt-1", "doc-fb-1", "doc-tt-1", "doc-tt-2", "doc-th-1"])

    def test_news_only_topic_has_null_totals_not_zero(self) -> None:
        """A topic with only News posts reports None totals and 0 posts_with_metrics."""

        members = [
            Member(T - timedelta(hours=2), "news", "news:a", document_id="n1"),
            Member(T - timedelta(hours=1), "news", "news:b", document_id="n2"),
        ]
        summary = engagement_summary(members)
        assert summary is not None
        self.assertIsNone(summary["views_total"])
        self.assertIsNone(summary["interactions_total"])
        self.assertEqual(summary["posts_total"], 2)
        self.assertEqual(summary["posts_with_metrics"], 0)
        self.assertEqual(summary["top_document_ids"], [])
        self.assertIsNone(engagement_summary([]))

    def test_latest_metrics_tracks_interactions_and_views_independently(self) -> None:
        """Latest observation wins per item; views are kept separate from interactions."""

        collection = _FakeCollection([
            {"content_item_id": "i1", "collected_at": "2026-11-01T10:00:00Z", "metrics": {"likes": 5, "comments": 2, "views": 100}},
            {"content_item_id": "i1", "collected_at": "2026-11-01T12:00:00Z", "metrics": {"likes": 10, "comments": 4, "shares": 1, "views": 250}},
            {"content_item_id": "i2", "collected_at": "2026-11-01T11:00:00Z", "metrics": {"views": 500}},
            {"content_item_id": "i3", "collected_at": "2026-11-01T11:00:00Z", "metrics": None},
        ])
        metrics = latest_metrics(collection, ["i1", "i2", "i3"])
        self.assertEqual(metrics["i1"], ItemMetrics(interactions=15.0, views=250))
        self.assertEqual(metrics["i2"], ItemMetrics(interactions=None, views=500))
        self.assertNotIn("i3", metrics)
        self.assertEqual(latest_interactions(collection, ["i1", "i2", "i3"]), {"i1": 15.0})

    def test_score_fields_include_active_weights(self) -> None:
        """`_score_fields` records the TrendScore component weights when score parameters are complete."""

        signals = TopicSignals(
            items=10, previous_items=2, baseline=2.0, channels=5, outside_channels=3, unknown_channel_items=0,
            sources={"tiktok": 6, "youtube": 4}, direction="INCREASING", window_counts=[10, 2],
            burst=0.8, velocity=0.7, concentration=0.6, spread=0.5, coverage=0.4, engagement=0.9, score=68.5,
        )
        params = ScoreParameters(n_star=5, k_b=2.0, k_v=2.0, rho=0.3, w_b=0.3, w_v=0.2, w_s=0.15, k_e=1.0, w_c=0.15, w_e=0.2)
        fields = _score_fields(signals, params)
        self.assertEqual(fields["score"], 68.5)
        self.assertEqual(fields["weights"], {"burst": 0.3, "velocity": 0.2, "spread": 0.15, "coverage": 0.15, "engagement": 0.2})


if __name__ == "__main__":
    unittest.main()
