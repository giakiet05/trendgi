"""Unit tests for YouTube comment collection, anonymization, and contract validation (plan v0.9.8 3.4, 3.5)."""

from __future__ import annotations

import io
import json
import unittest
from urllib.error import HTTPError

from scraper_shared.comments import hash_author, select_top_for_comments
from trend_contracts import (
    ContentType,
    DiscoveryMethod,
    DiscoveryScope,
    MetricMethod,
    RawPostEvent,
    Source,
)
from trend_contracts.validation import validate_raw_post
from youtube_scraper.api_client import YouTubeApiClient
from youtube_scraper.comments import YouTubeCommentEnricher, parse_comment_threads
from youtube_scraper.errors import TargetUnavailableError, YouTubeError
from youtube_scraper.timeouts import Deadline


def _video_event(video_id: str, *, likes: int = 10, comments: int = 5, views: int = 100) -> RawPostEvent:
    """Build a minimal valid YouTube RawPostEvent for comment enrichment tests."""

    return {
        "schema_version": 2,
        "event_id": f"evt-{video_id}",
        "source": Source.YOUTUBE,
        "external_id": video_id,
        "content_type": ContentType.VIDEO,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": "2026-12-06T08:00:00Z",
        "collected_at": "2026-12-06T09:00:00Z",
        "content": {
            "title": f"Video {video_id}",
            "text": "Description",
            "tags": None,
            "language": "vi",
            "thumbnail_url": None,
            "duration_seconds": 60,
            "media": None,
            "media_completeness": "UNKNOWN",
        },
        "author": {"external_id": "UC1234567890123456789012", "username": None, "display_name": "Ch", "followers": None, "verified": None},
        "metrics": {
            "observed_at": "2026-12-06T09:00:00Z",
            "method": MetricMethod.OFFICIAL_API,
            "views": views,
            "likes": likes,
            "comments": comments,
            "shares": None,
            "reposts": None,
            "quotes": None,
            "saves": None,
        },
        "discovery": {"method": DiscoveryMethod.TARGET_ACCOUNT, "scope": DiscoveryScope.SEED, "target": "UC1234567890123456789012", "query": None},
        "source_specific": {},
    }


class _StubClient:
    """Offline YouTube API stub returning canned commentThreads responses or raising configured errors."""

    def __init__(self, responses: dict[str, dict | Exception]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(self, endpoint: str, params: dict[str, str], deadline: Deadline) -> dict:
        self.calls.append((endpoint, dict(params)))
        outcome = self._responses[params["videoId"]]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _DisabledCommentsOpener:
    """HTTP transport stub returning a realistic YouTube 403 commentsDisabled response."""

    def open(self, request, *, timeout: float):
        body = json.dumps({
            "error": {"code": 403, "errors": [{"reason": "commentsDisabled", "message": "Comments are disabled."}]}
        }).encode("utf-8")
        raise HTTPError(request.full_url, 403, "Forbidden", hdrs=None, fp=io.BytesIO(body))


class YouTubeCommentsTests(unittest.TestCase):
    """Verify comment parsing, privacy hashing, top-K selection, and commentsDisabled handling."""

    def test_parses_threads_and_hashes_author_without_exposing_name(self) -> None:
        """Comment items keep text, likes, UTC timestamp and salted author_hash without raw usernames."""

        payload = {
            "items": [
                {
                    "id": "Ugx1",
                    "snippet": {
                        "topLevelComment": {
                            "id": "Ugx1",
                            "snippet": {
                                "textOriginal": "Video rất hay và chi tiết!",
                                "likeCount": 42,
                                "publishedAt": "2026-12-06T08:30:00Z",
                                "authorDisplayName": "Nguyen Van A",
                                "authorChannelId": {"value": "UCauthor1"},
                            },
                        }
                    },
                },
                {
                    "id": "Ugx2",
                    "snippet": {
                        "topLevelComment": {
                            "id": "Ugx2",
                            "snippet": {"textDisplay": "Đồng tình luôn", "likeCount": 7, "publishedAt": "2026-12-06T08:45:00Z"},
                        }
                    },
                },
            ]
        }
        items = parse_comment_threads(payload, salt="test-salt", max_items=20)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["external_id"], "Ugx1")
        self.assertEqual(items[0]["text"], "Video rất hay và chi tiết!")
        self.assertEqual(items[0]["likes"], 42)
        self.assertEqual(items[0]["author_hash"], hash_author(Source.YOUTUBE, "UCauthor1", salt="test-salt"))
        self.assertNotIn("Nguyen Van A", json.dumps(items))
        self.assertIsNone(items[1]["author_hash"])

    def test_enricher_selects_top_k_skips_zero_comments_and_handles_disabled(self) -> None:
        """Top K videos by interactions are enriched, zero-comment videos are skipped, and commentsDisabled becomes UNAVAILABLE."""

        v_high = _video_event("aaaaaaaaaaa", likes=500, comments=50)
        v_disabled = _video_event("bbbbbbbbbbb", likes=300, comments=20)
        v_low = _video_event("ccccccccccc", likes=10, comments=2)
        v_zero = _video_event("ddddddddddd", likes=900, comments=0)
        client = _StubClient({
            "aaaaaaaaaaa": {
                "items": [{
                    "id": "c1",
                    "snippet": {"topLevelComment": {"id": "c1", "snippet": {"textOriginal": "Top comment", "likeCount": 99, "publishedAt": "2026-12-06T08:10:00Z"}}},
                }]
            },
            "bbbbbbbbbbb": TargetUnavailableError("disabled", code="COMMENTS_DISABLED"),
        })
        enricher = YouTubeCommentEnricher(client, max_posts_per_target=2, max_comments_per_post=20, author_hash_salt="salt", enabled=True)
        attempted = enricher.enrich_batch([v_low, v_zero, v_disabled, v_high], Deadline.after(30))
        self.assertEqual(attempted, 2)
        self.assertEqual(v_high["content"]["comments"]["status"], "SUCCESS")
        self.assertEqual(len(v_high["content"]["comments"]["items"]), 1)
        self.assertEqual(v_disabled["content"]["comments"]["status"], "UNAVAILABLE")
        self.assertEqual(v_disabled["content"]["comments"]["error_code"], "COMMENTS_DISABLED")
        self.assertNotIn("comments", v_low["content"])
        self.assertNotIn("comments", v_zero["content"])
        validate_raw_post(v_high)
        validate_raw_post(v_disabled)

    def test_api_client_maps_403_comments_disabled_to_target_unavailable(self) -> None:
        """YouTubeApiClient translates HTTP 403 commentsDisabled into COMMENTS_DISABLED instead of API_FORBIDDEN."""

        client = YouTubeApiClient("fake-key", opener=_DisabledCommentsOpener())
        with self.assertRaises(TargetUnavailableError) as ctx:
            client.get("commentThreads", {"part": "snippet", "videoId": "bbbbbbbbbbb"}, Deadline.after(10))
        self.assertEqual(ctx.exception.code, "COMMENTS_DISABLED")

    def test_fatal_quota_error_propagates_from_enricher(self) -> None:
        """Quota exhaustion must propagate so the poll stops instead of swallowing quota errors."""

        client = _StubClient({"aaaaaaaaaaa": YouTubeError("quota", code="QUOTA_EXCEEDED")})
        enricher = YouTubeCommentEnricher(client, max_posts_per_target=1, enabled=True)
        with self.assertRaises(YouTubeError) as ctx:
            enricher.enrich_batch([_video_event("aaaaaaaaaaa")], Deadline.after(10))
        self.assertEqual(ctx.exception.code, "QUOTA_EXCEEDED")

    def test_select_top_for_comments_orders_by_interactions(self) -> None:
        """Selection ranks by interactions descending and ignores zero-comment videos."""

        events = [_video_event("11111111111", likes=5, comments=1), _video_event("22222222222", likes=50, comments=10)]
        picked = select_top_for_comments(events, limit=1)
        self.assertEqual([e["external_id"] for e in picked], ["22222222222"])


if __name__ == "__main__":
    unittest.main()
