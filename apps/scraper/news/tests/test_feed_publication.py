"""Exercise feed-at-a-time publication with real collection and fake I/O boundaries."""

import threading
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_service as fixtures
from news_scraper.collector import FeedResult
from news_scraper.config import PublisherSeed
from scraper_shared.control import PollCancelled, PollControl
from scraper_shared.kafka import PublishError
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus


def article(name: str, feed_url: str):
    """Build an independent article identity with feed-local discovery metadata."""
    event = fixtures.raw_event()
    event["external_id"] = event["url"] = f"https://example.com/{name}"
    event["event_id"] = name
    event["discovery"]["target"] = feed_url
    event["source_specific"]["rss"]["feed_urls"] = [feed_url]
    return event


class FeedPublicationTests(unittest.TestCase):
    """Verify streaming, run-scoped deduplication, confirmed counters and control safety."""

    setUp = fixtures.ServiceTests.setUp
    service = fixtures.ServiceTests.service

    def test_feed_batches_deduplicate_and_preserve_first_discovery(self) -> None:
        """Publish each feed's unique articles once, preserving the earliest payload."""
        urls = ["https://example.com/feed/1", "https://example.com/feed/2"]
        first = article("shared", urls[0])
        duplicate = article("shared", urls[1])
        duplicate["content"]["title"] = "Later title"
        second = article("second", urls[1])
        progress = []
        feeds = [FeedResult(urls[0], 2, [first, first]), FeedResult(urls[1], 2, [duplicate, second])]
        with TemporaryDirectory() as directory, patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=feeds):
            result = self.service().run_poll(output_root=Path(directory), progress=progress.append)
            self.assertEqual(len((result.output_dir / "raw-news.jsonl").read_text().splitlines()), 2)
        self.assertEqual(self.publisher.batches, [[first], [second]])
        self.assertEqual(self.publisher.raw[0]["source_specific"]["rss"]["feed_urls"], [urls[0]])
        self.assertEqual(self.publisher.raw[0]["content"]["title"], "Story")
        self.assertEqual((result.feeds_collected, result.item_occurrences, result.items_published), (2, 4, 2))
        self.assertEqual(progress, [{"items_published": 1}, {"items_published": 2}])

    def test_dedup_spans_publishers_but_resets_for_new_run(self) -> None:
        """A URL seen in another publisher is skipped only within the same run."""
        service = self.service()
        service._seeds["second"] = PublisherSeed(name="second", publisher_id="example.com", publisher_name="Second", feed_urls=self.seed.feed_urls)
        feed = FeedResult(self.seed.feed_urls[0], 1, [fixtures.raw_event()])
        with patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), patch("news_scraper.collector.collect_feed", return_value=feed):
            first = service.run_poll(poll_id="first")
            second = service.run_poll(poll_id="second")
        self.assertEqual((first.items_published, second.items_published), (1, 1))
        self.assertEqual(len(self.publisher.batches), 2)

    def test_fast_feed_is_published_before_slow_feed_finishes(self) -> None:
        """Kafka sees a completed feed while another HTTP worker is still blocked."""
        urls = ["https://example.com/slow", "https://example.com/fast"]
        slow_entered, release_slow, published = threading.Event(), threading.Event(), threading.Event()
        service = self.service()
        service._settings = replace(self.settings, workers=2)
        results, errors = [], []
        publish = self.publisher.publish_raw_posts

        def collect(_publisher, url, *_args):
            """Let the fast feed finish while holding the slow feed request open."""
            if url == urls[0]:
                slow_entered.set()
                if not release_slow.wait(5):
                    raise RuntimeError("slow test feed was not released")
            elif not slow_entered.wait(5):
                raise RuntimeError("slow test feed did not start")
            return FeedResult(url, 1, [article(url.rsplit("/", 1)[1], url)])

        def deliver(events):
            """Expose a confirmed fast-feed delivery to the test thread."""
            count = publish(events)
            published.set()
            return count

        def owner():
            """Capture the real service outcome without losing background exceptions."""
            try:
                results.append(service.run_poll())
            except Exception as error:
                errors.append(error)

        with patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=collect), patch.object(self.publisher, "publish_raw_posts", side_effect=deliver):
            thread = threading.Thread(target=owner)
            thread.start()
            try:
                self.assertTrue(published.wait(3))
                self.assertEqual([event["event_id"] for event in self.publisher.raw], ["fast"])
                self.assertTrue(thread.is_alive())
            finally:
                release_slow.set()
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(results[0].items_published, 2)

    def test_partial_delivery_stops_without_retry_and_keeps_prior_acks(self) -> None:
        """A later failed batch adds only its confirmed count and stops new feeds."""
        urls = [f"https://example.com/feed/{index}" for index in range(3)]
        first, second, third = [article(str(index), urls[min(index, 1)]) for index in range(3)]
        feeds = [FeedResult(urls[0], 1, [first]), FeedResult(urls[1], 2, [second, third])]
        progress = []
        with patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=feeds) as collect, patch.object(self.publisher, "publish_raw_posts", side_effect=[1, PublishError("delivery failed", acknowledged_count=1)]) as publish:
            with self.assertRaises(PollExecutionError) as raised:
                self.service().run_poll(progress=progress.append)
        self.assertEqual(raised.exception.code, "PUBLISH_FAILED")
        self.assertEqual(raised.exception.outcome.items_published, 2)
        self.assertEqual((collect.call_count, publish.call_count), (2, 2))
        self.assertEqual(progress, [{"items_published": 1}, {"items_published": 2}])
        self.assertEqual(self.publisher.health, [])

    def test_failed_feed_does_not_discard_already_published_feed(self) -> None:
        """A parse or request error degrades coverage without losing earlier data."""
        urls = ["https://example.com/ok", "https://example.com/broken"]
        with patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=[FeedResult(urls[0], 1, [fixtures.raw_event()]), ValueError("invalid feed")]):
            result = self.service().run_poll()
        self.assertEqual((result.status, result.items_published, result.feed_failures), (HealthStatus.DEGRADED, 1, 1))
        self.assertEqual(len(self.publisher.batches), 1)

    def test_health_delivery_failure_preserves_all_raw_acknowledgments(self) -> None:
        """Fail the run when final health delivery fails, retaining delivered raw counts."""
        with patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), patch("news_scraper.collector.collect_feed", return_value=FeedResult(self.seed.feed_urls[0], 1, [fixtures.raw_event()])), patch.object(self.publisher, "publish_source_health", side_effect=PublishError("offline")):
            with self.assertRaises(PollExecutionError) as raised:
                self.service().run_poll()
        self.assertEqual((raised.exception.code, raised.exception.outcome.items_published), ("PUBLISH_FAILED", 1))

    def test_invalid_feed_events_stop_before_delivery(self) -> None:
        """Invalid raw data stops collection instead of being recorded as a fetch failure."""
        invalid = fixtures.raw_event()
        invalid["schema_version"] = -1
        with patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), patch("news_scraper.collector.collect_feed", return_value=FeedResult(self.seed.feed_urls[0], 1, [invalid])):
            with self.assertRaises(PollExecutionError) as raised:
                self.service().run_poll()
        self.assertEqual((raised.exception.code, raised.exception.outcome.items_published), ("INVALID_EVENT", 0))
        self.assertEqual(self.publisher.batches, [])

    def test_diagnostic_write_failure_keeps_confirmed_counts(self) -> None:
        """A failed optional mirror never causes acknowledged data to be republished."""
        with TemporaryDirectory() as directory, patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), patch("news_scraper.collector.collect_feed", return_value=FeedResult(self.seed.feed_urls[0], 1, [fixtures.raw_event()])), patch("news_scraper.service._append_jsonl", side_effect=OSError("disk full")):
            with self.assertRaises(PollExecutionError) as raised:
                self.service().run_poll(output_root=Path(directory))
        self.assertEqual((raised.exception.code, raised.exception.outcome.items_published), ("OUTPUT_WRITE_FAILED", 1))
        self.assertEqual(len(self.publisher.batches), 1)

    def test_pause_and_cancel_drain_inflight_feeds_without_republication(self) -> None:
        """Pause stops new feeds while in-flight ones finish; cancel skips unstarted feeds and health."""
        urls = [f"https://example.com/feed/{index}" for index in range(5)]
        control = PollControl()
        control.start()
        entered, release, first_ack = threading.Event(), threading.Event(), threading.Event()
        service = self.service()
        service._settings = replace(self.settings, workers=2)
        calls, errors = [], []

        def collect(_publisher, url, *_args):
            """Let the first feed finish; hold every later feed until the test releases them."""
            calls.append(url)
            if url != urls[0]:
                if url == urls[1]:
                    entered.set()
                if not release.wait(5):
                    raise RuntimeError("test did not release in-flight feed")
            return FeedResult(url, 1, [article(url.rsplit("/", 1)[1], url)])

        def progress(_values):
            """Signal that at least one feed has reached Kafka acknowledgment."""
            first_ack.set()

        def owner():
            """Bind cooperative control to the service owner, never HTTP worker threads."""
            try:
                with control.bind():
                    service.run_poll(progress=progress)
            except Exception as error:
                errors.append(error)

        with patch("news_scraper.service.discover_feed_urls", return_value=urls), patch("news_scraper.collector.collect_feed", side_effect=collect):
            thread = threading.Thread(target=owner)
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                self.assertTrue(first_ack.wait(3))
                control.request("pause", 1)
                self.assertEqual(control.state, "PAUSE_REQUESTED")
                release.set()
                with control.condition:
                    self.assertTrue(control.condition.wait_for(lambda: control.state == "PAUSED", timeout=3))
                    # The window refilled once after the first feed: feeds 0, 1 and 2 started, 3 and 4 never.
                    self.assertEqual(len(self.publisher.raw), 2)
                    self.assertEqual(len(calls), 3)
                    control.request("cancel", 2)
            finally:
                release.set()
                if thread.is_alive():
                    control.request("cancel", 2)
                thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], PollCancelled)
        self.assertEqual(len(self.publisher.batches), 3)
        self.assertEqual(sorted(calls), urls[:3])
        self.assertEqual(self.publisher.health, [])


class LedgerTests(unittest.TestCase):
    """A fully collected publisher only republishes recent articles (scraper speed-up, 05/12/2026)."""

    setUp = fixtures.ServiceTests.setUp
    service = fixtures.ServiceTests.service

    def dated(self, name: str, published_at: str) -> dict:
        """Return an article of the fixture feed published at an ISO time."""
        event = article(name, self.seed.feed_urls[0])
        event["published_at"] = published_at
        return event

    def test_known_publisher_skips_articles_older_than_its_window(self) -> None:
        """First poll publishes everything; the next one only what is newer than the 24 h window."""
        from scraper_shared.ledger import TargetLedger

        old = self.dated("old", "2026-10-20T01:00:00Z")
        new = self.dated("new", "2026-10-22T20:00:00Z")
        undated = article("undated", self.seed.feed_urls[0])
        feed = FeedResult(self.seed.feed_urls[0], 3, [old, new, undated])
        with TemporaryDirectory() as directory, \
                patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), \
                patch("news_scraper.collector.collect_feed", return_value=feed):
            service = self.service()
            service._ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            first = service.run_poll(poll_id="first")
            second = service.run_poll(poll_id="second")
        self.assertEqual(first.items_published, 3)
        # The old article is skipped; an article without a date is always kept.
        self.assertEqual(second.items_published, 2)
        self.assertEqual({event["external_id"] for event in self.publisher.batches[-1]}, {new["external_id"], undated["external_id"]})

    def test_publisher_with_a_failed_feed_keeps_its_full_window(self) -> None:
        """A failed feed means its articles may be missing, so the publisher is not recorded."""
        from scraper_shared.ledger import TargetLedger

        urls = ["https://example.com/feed/1", "https://example.com/feed/2"]

        def collect(_publisher, url, *_args):
            if url == urls[1]:
                raise OSError("feed down")
            return FeedResult(url, 1, [self.dated("a", "2026-10-22T20:00:00Z")])

        with TemporaryDirectory() as directory, patch("news_scraper.service.discover_feed_urls", return_value=urls), \
                patch("news_scraper.collector.collect_feed", side_effect=collect):
            service = self.service()
            service._ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            service.run_poll(poll_id="only")
            self.assertEqual(service._ledger.max_age_hours("example", 0), 0)
