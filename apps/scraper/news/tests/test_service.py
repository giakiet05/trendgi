"""Verify News poll orchestration, file mirroring, and event publication."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid7

from trend_contracts import (
    RAW_POST_SCHEMA_VERSION,
    ContentType,
    DiscoveryMethod,
    DiscoveryScope,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from news_scraper.collector import FeedResult, PublisherResult
from news_scraper.config import PublisherSeed, ScraperSettings
from news_scraper.service import NewsScraperService
from scraper_shared.logging import configure_logging
from scraper_shared.api.commands import PollCommand


def raw_event() -> RawPostEvent:
    """Create one contract-shaped News event for service tests."""

    return RawPostEvent(
        schema_version=RAW_POST_SCHEMA_VERSION,
        event_id="event-1",
        source=Source.NEWS,
        external_id="https://example.com/story",
        content_type=ContentType.ARTICLE,
        url="https://example.com/story",
        published_at=None,
        collected_at="2026-10-23T01:00:00Z",
        content={
            "title": "Story",
            "text": "Summary",
            "tags": None,
            "language": "vi",
            "thumbnail_url": None,
            "media": None, "media_completeness": "UNKNOWN", "duration_seconds": None,
        },
        author={
            "external_id": "example.com",
            "username": None,
            "display_name": "Example",
            "followers": None,
            "verified": None,
        },
        metrics=None,
        discovery={
            "method": DiscoveryMethod.RSS,
            "scope": DiscoveryScope.SEED,
            "target": "https://example.com/rss",
            "query": None,
        },
        source_specific={"rss": {"feed_urls": ["https://example.com/rss"], "observations": []}},
    )


class FakePublisher:
    """Capture events without requiring a Kafka broker."""

    def __init__(self) -> None:
        """Initialize captured raw and health event buffers."""

        self.raw: list[RawPostEvent] = []
        self.batches: list[list[RawPostEvent]] = []
        self.health: list[SourceHealthEvent] = []

    def publish_raw_posts(self, events) -> int:
        """Capture raw events and report them as acknowledged."""

        records = list(events)
        self.batches.append(records)
        self.raw.extend(records)
        return len(records)

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Capture one source health event."""

        self.health.append(event)


class ServiceTests(unittest.TestCase):
    """Verify one-poll status and diagnostic artifact behavior."""

    def test_backend_publisher_and_options_are_poll_local(self) -> None:
        """Map complete RSS definitions and restore defaults on the following poll."""

        service = self.service()
        command = PollCommand(command_id=str(uuid7()), targets=[{
            "kind": "SEED", "target_key": " NEW ", "display_name": "New Publisher",
            "channel_config": {"publisher_id": "new.example", "feed_urls": ["https://new.example/rss"],
                               "default_timezone": "Asia/Ho_Chi_Minh", "feed_path_prefixes": ["/rss"]},
        }], options={"request_timeout_seconds": 9, "worker_count": 3, "item_limit_per_feed": 4})
        def empty_feed(*args, **kwargs):
            """Deliver one valid empty feed using the poll-local publisher."""
            kwargs["on_feed"](FeedResult(args[1][0], 0, []))
            return PublisherResult(args[0], 1, 1, 0, 0)

        with patch("news_scraper.service.discover_feed_urls", return_value=["https://new.example/rss"]) as discover, patch("news_scraper.service.collect_publisher", side_effect=empty_feed) as collect:
            self.assertEqual(service.run_poll(command=command, poll_id="first").targets_requested, 1)
            publisher = discover.call_args.args[0]
            self.assertEqual((publisher.name, publisher.publisher_id, publisher.publisher_name), ("new", "new.example", "New Publisher"))
            self.assertEqual(publisher.feed_urls, ("https://new.example/rss",))
            self.assertEqual(publisher.default_timezone, "Asia/Ho_Chi_Minh")
            self.assertEqual(collect.call_args.args[2:5], (4, 9, 3))
            service.run_poll(command=PollCommand(command_id=str(uuid7()), targets=command.targets), poll_id="second")
            self.assertEqual(collect.call_args.args[2:5], (10, 1, 1))
        self.assertEqual(service._seeds, {"example": self.seed})

    def setUp(self) -> None:
        """Provide deterministic settings, seed, logger, and identifiers."""

        self.seed = PublisherSeed(
            name="example",
            publisher_id="example.com",
            publisher_name="Example",
            feed_urls=("https://example.com/rss",),
        )
        self.settings = ScraperSettings("kafka:9092", "news-test", 1.0, Path("seeds.json"), 1.0, 1, 10)
        self.publisher = FakePublisher()
        self.identities = iter(["01900000-0000-7000-8000-000000000001", "01900000-0000-7000-8000-000000000002"])

    def service(self) -> NewsScraperService:
        """Create a deterministic service for one test."""

        return NewsScraperService(
            self.settings,
            {"example": self.seed},
            self.publisher,
            configure_logging("news"),
            clock=lambda: datetime(2026, 10, 23, 1, 0, tzinfo=timezone.utc),
            id_factory=lambda: next(self.identities),
        )

    @patch("news_scraper.service.discover_feed_urls", return_value=["https://example.com/rss"])
    @patch("news_scraper.service.collect_publisher")
    def test_healthy_poll_writes_same_events_and_publishes_health(self, collect, _discover) -> None:
        """Mirror the Kafka payloads under the poll ID and report success."""

        def completed_feed(*args, **kwargs):
            """Deliver one article before reporting collection coverage."""
            kwargs["on_feed"](FeedResult(args[1][0], 1, [raw_event()]))
            return PublisherResult(self.seed, 1, 1, 0, 1)

        collect.side_effect = completed_feed
        with TemporaryDirectory() as directory:
            result = self.service().run_poll(["example"], Path(directory))
            self.assertEqual(result.status, HealthStatus.HEALTHY)
            self.assertEqual(result.items_published, 1)
            raw_path = result.output_dir / "raw-news.jsonl"
            health_path = result.output_dir / "source-health.jsonl"
            self.assertEqual(json.loads(raw_path.read_text(encoding="utf-8"))["event_id"], "event-1")
            health = json.loads(health_path.read_text(encoding="utf-8"))
            self.assertEqual(health["status"], "HEALTHY")
            self.assertEqual(health["last_success_at"], health["observed_at"])
        self.assertEqual(self.publisher.raw[0]["event_id"], "event-1")
        self.assertEqual(self.publisher.health[0]["status"], HealthStatus.HEALTHY)

    @patch("news_scraper.service.discover_feed_urls", side_effect=OSError("offline"))
    def test_failed_source_reports_down_without_inventing_success(self, _discover) -> None:
        """Publish DOWN when no feed can be collected and omit success time."""

        result = self.service().run_poll(["example"])
        self.assertEqual(result.status, HealthStatus.DOWN)
        self.assertEqual(result.items_published, 0)
        self.assertNotIn("last_success_at", self.publisher.health[0])

    def test_unknown_publisher_fails_before_publication(self) -> None:
        """Reject a command that names an unconfigured publisher seed."""

        with self.assertRaisesRegex(ValueError, "Unknown News publisher"):
            self.service().run_poll(["missing"])
        self.assertEqual(self.publisher.raw, [])
        self.assertEqual(self.publisher.health, [])

    @patch("news_scraper.service.discover_feed_urls", return_value=["https://example.com/rss"])
    @patch("news_scraper.service.collect_publisher")
    def test_feed_coverage_controls_health_and_failed_publishers(self, collect, _discover) -> None:
        """Treat empty valid feeds as healthy and all failed feeds as a failed publisher."""

        for collected, failures, status, failed_targets in (
            (0, 2, HealthStatus.DOWN, 1),
            (1, 1, HealthStatus.DEGRADED, 0),
            (2, 0, HealthStatus.HEALTHY, 0),
        ):
            with self.subTest(collected=collected, failures=failures):
                self.setUp()
                def completed_feeds(*args, **kwargs):
                    """Deliver each valid empty feed and summarize failed requests."""
                    for index in range(collected):
                        kwargs["on_feed"](FeedResult(f"https://example.com/rss/{index}", 0, []))
                    return PublisherResult(self.seed, 2, collected, failures, 0)

                collect.side_effect = completed_feeds
                result = self.service().run_poll()
                self.assertEqual((result.status, result.targets_failed, result.items_published), (status, failed_targets, 0))
                self.assertEqual("last_success_at" in self.publisher.health[-1], status == HealthStatus.HEALTHY)

    @patch("news_scraper.service.discover_feed_urls", return_value=["https://example.com/rss"])
    @patch("news_scraper.service.collect_publisher")
    def test_mixed_publishers_preserve_partial_coverage(self, collect, _discover) -> None:
        """Report one failed publisher while another returns a valid empty feed."""

        service = self.service()
        service._seeds["second"] = self.seed
        results = iter([PublisherResult(self.seed, 1, 0, 1, 0), PublisherResult(self.seed, 1, 1, 0, 0)])

        def completed_publisher(*args, **kwargs):
            """Deliver the successful publisher's empty feed after a failed publisher."""
            result = next(results)
            if result.feeds_collected:
                kwargs["on_feed"](FeedResult(args[1][0], 0, []))
            return result

        collect.side_effect = completed_publisher
        result = service.run_poll()
        self.assertEqual((result.status, result.targets_requested, result.targets_failed), (HealthStatus.DEGRADED, 2, 1))


if __name__ == "__main__":
    unittest.main()
