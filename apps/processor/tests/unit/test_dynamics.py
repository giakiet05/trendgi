"""Unit tests for topic spread and engagement summaries."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.dynamics import (
    DYNAMICS_WINDOWS,
    Member,
    engagement_summary,
    topic_dynamics,
)
from trend_processor.storage.observations import (
    ItemMetrics,
    latest_interactions,
    latest_metrics,
)

T = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)


class TopicDynamicsTests(unittest.TestCase):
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
        dynamics = topic_dynamics(members, {"news:vnexpress"}, T, 6)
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

        dynamics = topic_dynamics([Member(T - timedelta(hours=1), "news", None)], set(), T, 6)
        assert dynamics is not None
        self.assertIsNone(dynamics["outside_seed_share"])
        self.assertIsNone(dynamics["top_channels_share"])
        self.assertIsNone(topic_dynamics([], set(), T, 6))

    def test_naive_times_are_utc(self) -> None:
        """MongoDB may return naive datetimes; they count as UTC."""

        dynamics = topic_dynamics([Member((T - timedelta(hours=1)).replace(tzinfo=None), "news", "n")], set(), T, 6)
        assert dynamics is not None
        self.assertEqual(dynamics["windows"][-1]["posts"], 1)


class _FakeCollection:
    """In-memory collection stub implementing `find` for `latest_metrics` tests."""

    def __init__(self, rows: list[dict]) -> None:
        self._rows = rows

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        wanted = set(query["content_item_id"]["$in"])
        return [row for row in self._rows if row["content_item_id"] in wanted and row.get("metrics") is not None]


class EngagementSummaryTests(unittest.TestCase):
    """Per-platform engagement totals, News-only handling, and top-5 ranking (plan v0.9.8 3.1, 3.3)."""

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
        metrics = latest_metrics(collection, ["i1", "i2", "i3"], T)
        self.assertEqual(metrics["i1"], ItemMetrics(interactions=15.0, views=250, read_at=T))
        self.assertEqual(metrics["i2"], ItemMetrics(interactions=None, views=500))
        self.assertNotIn("i3", metrics)
        self.assertEqual(latest_interactions(collection, ["i1", "i2", "i3"]), {"i1": 15.0})

    def test_reads_after_the_evaluation_time_are_ignored(self) -> None:
        """A replayed run sees the numbers of its own time; a read exactly at that time counts."""

        collection = _FakeCollection([
            {"content_item_id": "i1", "collected_at": "2026-11-01T12:00:00Z", "metrics": {"likes": 5, "views": 50}},
            # A read half a second later sorts before the one above as text.
            {"content_item_id": "i1", "collected_at": "2026-11-01T12:00:00.500000Z", "metrics": {"likes": 900, "views": 9000}},
            {"content_item_id": "i2", "collected_at": "2026-11-02T12:00:00Z", "metrics": {"likes": 7}},
        ])
        self.assertEqual(latest_metrics(collection, ["i1", "i2"], T), {"i1": ItemMetrics(interactions=5.0, views=50, read_at=T)})
        self.assertEqual(latest_interactions(collection, ["i1", "i2"]), {"i1": 900.0, "i2": 7.0})

    def test_each_number_comes_from_its_latest_read_with_a_value(self) -> None:
        """A read that missed the likes does not erase the likes read before."""

        collection = _FakeCollection([
            {"content_item_id": "i1", "collected_at": "2026-11-01T08:00:00Z", "metrics": {"likes": 100, "comments": 2, "views": None}},
            {"content_item_id": "i1", "collected_at": "2026-11-01T10:00:00Z", "metrics": {"likes": None, "comments": 6}},
        ])
        self.assertEqual(latest_metrics(collection, ["i1"], T)["i1"], ItemMetrics(interactions=106.0, views=None, read_at=T - timedelta(hours=2)))

    def test_threads_post_without_likes_counts_them_as_zero(self) -> None:
        """Threads leaves out the likes of an unliked post; with nothing read at all the post has no interactions."""

        collection = _FakeCollection([
            {"content_item_id": "quiet", "collected_at": "2026-11-01T10:00:00Z", "metrics": {"likes": None, "comments": 0, "reposts": None}},
            {"content_item_id": "unread", "collected_at": "2026-11-01T10:00:00Z", "metrics": {"likes": None, "comments": None, "reposts": None}},
        ])
        metrics = latest_metrics(collection, ["quiet", "unread"], T)
        self.assertEqual(metrics["quiet"].interactions, 0.0)
        self.assertNotIn("unread", metrics)


if __name__ == "__main__":
    unittest.main()
