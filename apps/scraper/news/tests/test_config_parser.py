"""Verify seed loading and the production parser adapted from the experiment."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from news_scraper.collector import collect_publisher, discover_feed_urls
from news_scraper.config import PublisherSeed, load_seeds
from news_scraper.parser import canonical_article_url, parse_feed_events, parse_rss_time
from scraper_shared.logging import configure_logging
from scraper_shared.validation import validate_raw_post

VNEXPRESS_RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Tin moi nhat - VnExpress RSS</title>
<item><title>News &amp;amp;aacute; title</title>
<link>https://vnexpress.net/story-123.html?utm_source=rss</link>
<guid>https://vnexpress.net/story-123.html</guid>
<description>&lt;p&gt;First &amp;amp; second.&lt;/p&gt;</description>
<pubDate>Sun, 18 Oct 2026 14:03:05 +0700</pubDate>
<enclosure url="https://images.example/story.jpg" type="image/jpeg" />
</item></channel></rss>"""


class ConfigTests(unittest.TestCase):
    """Verify closed, explicit JSON publisher configuration."""

    def test_repository_seeds_load_all_experiment_publishers(self) -> None:
        """Load the migrated seed list without legacy publisher aliases."""

        path = Path(__file__).parents[1] / "seeds.json"
        seeds = load_seeds(path)
        self.assertEqual(len(seeds), 26)
        self.assertIn("vnexpress", seeds)
        self.assertNotIn("nld", seeds)
        self.assertEqual(seeds["tuoitre"].default_timezone, "Asia/Ho_Chi_Minh")

    def test_seed_file_rejects_unknown_fields(self) -> None:
        """Fail startup when seed configuration contains a misspelled field."""

        with TemporaryDirectory() as directory:
            path = Path(directory) / "seeds.json"
            path.write_text(
                json.dumps(
                    {
                        "publishers": [
                            {
                                "name": "example",
                                "publisher_id": "example.com",
                                "publisher_name": "Example",
                                "feed_urls": ["https://example.com/rss.xml"],
                                "typo": True,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "unsupported fields"):
                load_seeds(path)


class ParserTests(unittest.TestCase):
    """Verify normalized output, timestamps, identity, and deduplication."""

    def setUp(self) -> None:
        """Create a VnExpress seed used by parser tests."""

        self.seed = PublisherSeed(
            name="vnexpress",
            rss_index_url="https://vnexpress.net/rss",
            publisher_id="vnexpress.net",
            publisher_name="VnExpress",
        )

    def test_maps_experiment_fixture_to_shared_contract(self) -> None:
        """Preserve the proven experiment mapping and validate its contract."""

        items_seen, events = parse_feed_events(
            self.seed,
            "https://vnexpress.net/rss/tin-moi-nhat.rss",
            VNEXPRESS_RSS,
            10,
            event_id_factory=lambda: "event-1",
        )
        self.assertEqual((items_seen, len(events)), (1, 1))
        event = events[0]
        validate_raw_post(event)
        self.assertEqual(event["external_id"], "https://vnexpress.net/story-123.html")
        self.assertEqual(event["published_at"], "2026-10-18T07:03:05Z")
        self.assertEqual(event["content"]["title"], "News á title")
        self.assertEqual(event["content"]["text"], "First & second.")
        self.assertIsNone(event["metrics"])

    def test_skips_items_without_a_contract_safe_public_url(self) -> None:
        """Do not emit a nullable URL that the shared contract forbids."""

        body = b"<rss><channel><item><guid>opaque-guid</guid></item></channel></rss>"
        items_seen, events = parse_feed_events(self.seed, "https://vnexpress.net/rss/home.rss", body, 0)
        self.assertEqual(items_seen, 1)
        self.assertEqual(events, [])

    def test_preserves_unknown_timezone_and_known_source_timezone(self) -> None:
        """Never invent publication time for a timezone-free feed value."""

        self.assertIsNone(parse_rss_time("10/18/2026 8:09:00 PM"))
        self.assertEqual(
            parse_rss_time("10/18/2026 8:09:00 PM", "Asia/Ho_Chi_Minh"),
            "2026-10-18T13:09:00Z",
        )

    def test_discovers_only_same_host_rss_links(self) -> None:
        """Ignore foreign and non-RSS links found on an official index page."""

        index = b'<a href="/home.rss">Home</a><a href="https://other.example/world.rss">Other</a><a href="/story.html">Story</a>'

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an RSS index fixture."""

            return index

        self.assertEqual(discover_feed_urls(self.seed, 1.0, fetch), ["https://vnexpress.net/home.rss"])

    def test_discover_feed_urls_skips_excluded_feeds(self) -> None:
        """Drop dead or malformed feed URLs configured in excluded_feed_urls."""

        index = b'<a href="/rss/home.rss">Home</a><a href="/rss/dead.rss?x=1">Dead</a>'
        seed = PublisherSeed(
            name="thanhnien",
            publisher_id="thanhnien.vn",
            publisher_name="Thanh Nien",
            rss_index_url="https://thanhnien.vn/rss.html",
            excluded_feed_urls=("https://thanhnien.vn/rss/dead.rss",),
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an index containing one healthy and one excluded feed."""

            return index

        self.assertEqual(discover_feed_urls(seed, 1.0, fetch), ["https://thanhnien.vn/rss/home.rss"])

    def test_discover_feed_urls_skips_html_index_self_link(self) -> None:
        """Do not treat an HTML index page ending in .rss as a feed when it links to itself."""

        index = b'<a href="/index.rss">Index</a><a href="/rss/home.rss">Home</a>'
        seed = PublisherSeed(
            name="soha",
            publisher_id="soha.vn",
            publisher_name="Soha",
            rss_index_url="https://soha.vn/index.rss",
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an HTML index that links to itself and one valid feed."""

            return index

        self.assertEqual(discover_feed_urls(seed, 1.0, fetch), ["https://soha.vn/rss/home.rss"])

    def test_delivers_each_feed_independently(self) -> None:
        """Deliver feed-local events for the service to deduplicate and publish."""

        feeds = ["https://vnexpress.net/rss/home.rss", "https://vnexpress.net/rss/world.rss"]

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Expose the same article from two feeds."""

            return VNEXPRESS_RSS

        completed = []
        result = collect_publisher(self.seed, feeds, 1, 1.0, 2, configure_logging("news"), "poll-1", fetch, on_feed=completed.append)
        self.assertEqual(result.item_occurrences, 2)
        self.assertEqual(result.feeds_collected, 2)
        self.assertEqual(len(completed), 2)
        self.assertEqual(completed[0].events[0]["external_id"], completed[1].events[0]["external_id"])
        for feed in completed:
            rss = feed.events[0]["source_specific"]["rss"]
            self.assertEqual(rss["feed_urls"], [feed.url])
            self.assertEqual(len(rss["observations"]), 1)

    def test_canonical_url_removes_tracking_and_foreign_hosts(self) -> None:
        """Use publisher URLs as identity without accepting another domain."""

        self.assertEqual(
            canonical_article_url("https://www.vnexpress.net/story.html?source=rss", "vnexpress.net"),
            "https://vnexpress.net/story.html",
        )
        self.assertIsNone(canonical_article_url("https://other.example/story.html", "vnexpress.net"))


if __name__ == "__main__":
    unittest.main()
