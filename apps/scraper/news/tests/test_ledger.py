"""Verify that runs publish only new or edited articles, across restarts and failures."""

import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_service as fixtures
from news_scraper.collector import FeedResult
from news_scraper.config import load_settings
from news_scraper.ledger import ArticleLedger
from news_scraper.service import NewsScraperService
from scraper_shared.kafka import PublishError
from scraper_shared.logging import configure_logging
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus

START = datetime(2026, 10, 23, 1, 0, tzinfo=timezone.utc)


def article(name: str, *, title: str = "Story", text: str = "Summary", published_at: str | None = "2026-10-22T20:00:00Z"):
    """Build one contract-shaped article with its own identity."""

    event = fixtures.raw_event()
    event["external_id"] = event["url"] = f"https://example.com/{name}"
    event["published_at"] = published_at
    event["content"]["title"], event["content"]["text"] = title, text
    return event


class LedgerTestCase(unittest.TestCase):
    """Run polls against one ledger file, building a new service each time like a restarted container."""

    def setUp(self) -> None:
        """Create a temporary ledger location and a 48-hour age window."""

        fixtures.ServiceTests.setUp(self)
        self.settings = replace(self.settings, max_age_hours=48)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "article-ledger.json"

    def poll(self, *events, hours: float = 0, service: NewsScraperService | None = None):
        """Poll one feed listing the given articles, `hours` after START, and return the result."""

        service = service or self.restarted(hours)
        feed = FeedResult(self.seed.feed_urls[0], len(events), list(events))
        with patch("news_scraper.service.discover_feed_urls", return_value=list(self.seed.feed_urls)), \
                patch("news_scraper.collector.collect_feed", return_value=feed):
            return service.run_poll()

    def restarted(self, hours: float = 0) -> NewsScraperService:
        """Build a service that shares only the ledger file with earlier ones."""

        ids = (f"01900000-0000-7000-8000-{number:012d}" for number in range(1, 100))
        return NewsScraperService(self.settings, {"example": self.seed}, self.publisher, configure_logging("news"),
                                  clock=lambda: START + timedelta(hours=hours), id_factory=lambda: next(ids),
                                  ledger=ArticleLedger(self.path))

    def published(self) -> list[str]:
        """Return and forget the article names published since the last call."""

        names = [event["external_id"].rsplit("/", 1)[1] for event in self.publisher.raw]
        self.publisher.raw.clear()
        return names

    def stored(self) -> set[str]:
        """Return the article names in the ledger file."""

        return {identity.rsplit("/", 1)[1] for identity in json.loads(self.path.read_text(encoding="utf-8"))}


class NewOnlyPublicationTests(LedgerTestCase):
    """The second run over the same feeds sends only what changed."""

    def test_second_run_publishes_only_new_and_edited_articles(self) -> None:
        """Skip the unchanged article, and send a new one, a new title and a new text."""

        self.poll(article("same"), article("retitled"), article("rewritten"))
        self.assertEqual(self.published(), ["same", "retitled", "rewritten"])
        second = (article("same"), article("retitled", title="New title"), article("rewritten", text="New text"), article("new"))
        self.assertEqual(self.poll(*second, hours=0.5).items_published, 3)
        self.assertEqual(self.published(), ["retitled", "rewritten", "new"])
        self.poll(*second, hours=1)
        self.assertEqual(self.published(), [], "an edit is published exactly once")

    def test_quiet_run_is_healthy(self) -> None:
        """A run with nothing new still reports HEALTHY with a success time."""

        self.poll(article("same"))
        result = self.poll(article("same"), hours=0.5)
        self.assertEqual((result.status, result.items_published, result.item_occurrences), (HealthStatus.HEALTHY, 0, 1))
        self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.HEALTHY)
        self.assertEqual(self.publisher.health[-1]["last_success_at"], self.publisher.health[-1]["observed_at"])

    def test_metadata_changes_are_not_edits(self) -> None:
        """Another feed, tag, image or publication time does not republish an article."""

        self.poll(article("same"))
        again = article("same", published_at="2026-10-22T21:00:00Z")
        again["content"]["tags"], again["content"]["thumbnail_url"] = ["tag"], "https://example.com/image.jpg"
        again["discovery"]["target"] = "https://example.com/other.rss"
        self.assertEqual(self.poll(again, hours=0.5).items_published, 0)

    def test_text_moving_between_title_and_body_is_an_edit(self) -> None:
        """Fingerprint the two fields separately."""

        self.poll(article("same", title="A b", text="c"))
        self.assertEqual(self.poll(article("same", title="A", text="b c"), hours=0.5).items_published, 1)


class RetentionTests(LedgerTestCase):
    """Entries leave the store with the age window, without causing republication."""

    def test_expired_articles_are_dropped_and_not_published(self) -> None:
        """Forget an article once it is older than the window; the age filter keeps skipping it."""

        self.poll(article("old"))
        self.poll(article("old"), article("fresh", published_at="2026-10-24T20:00:00Z"), hours=48)
        self.assertEqual(self.published(), ["old", "fresh"])
        self.assertEqual(self.stored(), {"fresh"})

    def test_undated_articles_stay_known_while_a_feed_lists_them(self) -> None:
        """Count an undated article from its last sighting, because the age filter never skips it."""

        for hours in (0, 40, 80):
            self.poll(article("undated", published_at=None), hours=hours)
        self.assertEqual(self.published(), ["undated"])
        self.poll(hours=129)
        self.assertEqual(self.stored(), set())

    def test_future_date_does_not_keep_an_entry_forever(self) -> None:
        """Count a wrongly dated article from its last sighting."""

        self.poll(article("future", published_at="2099-01-01T00:00:00Z"))
        self.poll(hours=49)
        self.assertEqual(self.stored(), set())

    def test_disabled_window_still_deduplicates_and_stays_bounded(self) -> None:
        """With no age window every item is eligible, so keep weeks-old articles until the feed drops them."""

        self.settings = replace(self.settings, max_age_hours=0)
        for hours in (0, 100, 200):
            self.poll(article("ancient", published_at="2020-01-01T00:00:00Z"), hours=hours)
        self.assertEqual(self.published(), ["ancient"])
        self.poll(hours=369)
        self.assertEqual(self.stored(), set())


class DeliveryFailureTests(LedgerTestCase):
    """Only confirmed deliveries enter the ledger."""

    def test_failed_batch_is_retried_and_confirmed_feeds_are_not(self) -> None:
        """Keep the first feed, and send the whole ambiguous batch again next run."""

        urls = ["https://example.com/1.rss", "https://example.com/2.rss"]
        feeds = [FeedResult(urls[0], 1, [article("sent")]), FeedResult(urls[1], 2, [article("lost"), article("unsure")])]

        def poll(hours: float):
            """Poll both feeds with a restarted service."""
            with patch("news_scraper.service.discover_feed_urls", return_value=urls), \
                    patch("news_scraper.collector.collect_feed", side_effect=feeds):
                return self.restarted(hours).run_poll()

        with patch.object(self.publisher, "publish_raw_posts", side_effect=[1, PublishError("offline", acknowledged_count=1)]):
            with self.assertRaises(PollExecutionError):
                poll(0)
        self.assertEqual(self.stored(), {"sent"})
        self.assertEqual(poll(0.5).items_published, 2)
        self.assertEqual(self.published(), ["lost", "unsure"])

    def test_failed_edit_is_retried(self) -> None:
        """Keep the old fingerprint until the edited article is confirmed."""

        self.poll(article("story"))
        self.published()
        edited = article("story", title="Edited")
        with patch.object(self.publisher, "publish_raw_posts", side_effect=PublishError("offline")):
            with self.assertRaises(PollExecutionError):
                self.poll(edited, hours=0.5)
        self.assertEqual(self.poll(edited, hours=1).items_published, 1)


class StoreFailureTests(LedgerTestCase):
    """A bad store never stops a run; it only costs one full republication."""

    def test_corrupt_store_is_logged_replaced_and_republished(self) -> None:
        """Start empty on invalid JSON, wrong shapes and invalid bytes, then write a valid file."""

        for content in (b"{broken", b"[]", b"\xff\xfe", b""):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                with self.assertLogs("scraper.news", "WARNING") as logs:
                    self.assertEqual(self.poll(article("story")).items_published, 1)
                self.assertIn("article_ledger_unreadable", logs.output[0])
                self.assertEqual(self.poll(article("story"), hours=0.5).items_published, 0)

    def test_malformed_entries_are_dropped_and_valid_ones_kept(self) -> None:
        """Republish only the articles whose entries cannot be read."""

        self.poll(article("good"), article("bad"), article("naive"))
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        raw["https://example.com/bad"] = 5
        raw["https://example.com/naive"][1] = "2026-10-22T20:00:00"
        self.path.write_text(json.dumps(raw), encoding="utf-8")
        self.published()
        self.poll(article("good"), article("bad"), article("naive"), hours=0.5)
        self.assertEqual(self.published(), ["bad", "naive"])

    def test_missing_store_republishes_once(self) -> None:
        """A lost file costs one full window."""

        self.poll(article("story"))
        self.path.unlink()
        self.assertEqual(self.poll(article("story"), hours=0.5).items_published, 1)
        self.assertEqual(self.poll(article("story"), hours=1).items_published, 0)

    def test_unwritable_store_still_deduplicates_in_process(self) -> None:
        """Log the failed write, finish the run healthy and keep remembering until a restart."""

        self.path = self.path.parent / "missing-directory" / "article-ledger.json"
        service = self.restarted()
        with self.assertLogs("scraper.news", "WARNING") as logs:
            self.assertEqual(self.poll(article("story"), service=service).status, HealthStatus.HEALTHY)
        self.assertIn("article_ledger_not_saved", logs.output[0])
        self.assertEqual(self.poll(article("story"), service=service).items_published, 0)


class LedgerSettingTests(unittest.TestCase):
    """The file location comes from the environment."""

    def test_default_override_and_empty(self) -> None:
        """Persist on the scraper volume by default; an empty value keeps the ledger in memory."""

        for environment, expected in (({}, Path("/app/tmp/article-ledger.json")),
                                      ({"NEWS_LEDGER_PATH": "/data/ledger.json"}, Path("/data/ledger.json")),
                                      ({"NEWS_LEDGER_PATH": ""}, None)):
            with self.subTest(environment=environment), patch.dict("os.environ", environment, clear=True):
                self.assertEqual(load_settings().ledger_path, expected)
