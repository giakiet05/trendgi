"""Verify RSS discovery, normalization, deduplication, and output behavior."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

from news_experiment import (
    FeedConfig,
    PUBLISHERS,
    PublisherConfig,
    canonical_article_url,
    collect_feed,
    collect_publisher,
    discover_feed_urls,
    fetch_url,
    parse_rss_time,
    write_events,
)


VNEXPRESS_RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Tin moi nhat - VnExpress RSS</title>
<item><title>News &amp;amp;aacute; title</title>
<link>https://vnexpress.net/story-123.html?utm_source=rss</link>
<guid>https://vnexpress.net/story-123.html</guid>
<description>&lt;p&gt;First &amp;amp; second.&lt;/p&gt;</description>
<pubDate>Sun, 18 Oct 2026 14:03:05 +0700</pubDate>
<enclosure url="https://images.example/story.jpg" type="image/jpeg" />
</item></channel></rss>"""

TUOITRE_RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>TUOI TRE ONLINE - RSS Feed</title><language>vi-vn</language>
<item><title>Tuoi Tre title</title><link>https://tuoitre.vn/story-456.htm</link>
<description>One short summary.</description><author>Reporter name</author>
<pubDate>10/18/2026 8:09:00&#8239;PM</pubDate>
</item></channel></rss>"""


class NewsExperimentTests(unittest.TestCase):
    """Cover RSS index discovery, identity, timezone, metadata, and output invariants."""

    def test_discovers_unique_same_host_rss_links(self) -> None:
        """Keep only normalized RSS links that belong to the publisher host."""
        publisher = PublisherConfig("example", "https://example.com/rss", "example.com", "Example")
        index = b"""
        <a href="/feeds/home.rss">Home</a>
        <a href="https://example.com/feeds/home.rss?source=index">Duplicate</a>
        <a href="https://example.com/feeds/world.RSS#top">World</a>
        <a href="https://other.example/feeds/foreign.rss">Foreign</a>
        <a href="/feeds/not-rss.xml">XML</a>
        """

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return a publisher RSS index fixture."""
            self.assertEqual(url, publisher.rss_index_url)
            self.assertEqual(host, publisher.publisher_id)
            return index

        self.assertEqual(
            discover_feed_urls(publisher, 1.0, fetch),
            ["https://example.com/feeds/home.rss", "https://example.com/feeds/world.RSS"],
        )

    def test_discovers_extensionless_feeds_for_a_configured_path_prefix(self) -> None:
        """Allow a publisher-specific RSS path when feed URLs lack .rss suffixes."""
        publisher = PublisherConfig(
            "example",
            "https://example.com/rss",
            "example.com",
            "Example",
            feed_path_prefixes=("/rss/",),
        )
        index = b'<a href="/rss/home">Home</a><a href="/article/rss-explained">Article</a>'

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an index containing one extensionless feed URL."""
            return index

        self.assertEqual(discover_feed_urls(publisher, 1.0, fetch), ["https://example.com/rss/home"])

    def test_fetch_url_decompresses_a_gzip_response(self) -> None:
        """Decode publisher responses that declare gzip content encoding."""
        response = MagicMock()
        response.geturl.return_value = "https://example.com/feed.rss"
        response.headers = {"Content-Encoding": "gzip"}
        response.read.return_value = gzip.compress(VNEXPRESS_RSS)
        response.__enter__.return_value = response

        with patch("news_experiment.urlopen", return_value=response):
            body = fetch_url("https://example.com/feed.rss", 1.0, 1_000_000, "example.com")

        self.assertEqual(body, VNEXPRESS_RSS)

    def test_uses_configured_direct_feed_without_fetching_an_index(self) -> None:
        """Return an official direct feed when a publisher has no RSS index page."""
        publisher = PublisherConfig(
            "example",
            None,
            "example.com",
            "Example",
            ("https://www.example.com/rss/home.rss?source=config",),
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Fail if direct-feed discovery performs an unnecessary request."""
            raise AssertionError(f"unexpected discovery request: {url}")

        self.assertEqual(discover_feed_urls(publisher, 1.0, fetch), ["https://www.example.com/rss/home.rss"])

    def test_accepts_an_rss_document_as_its_own_discovery_endpoint(self) -> None:
        """Treat an RSS index URL as a feed when the response is RSS XML."""
        publisher = PublisherConfig("example", "https://example.com/rss", "example.com", "Example")

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return a direct RSS document from the configured discovery URL."""
            return VNEXPRESS_RSS

        self.assertEqual(discover_feed_urls(publisher, 1.0, fetch), ["https://example.com/rss"])

    def test_accepts_whitespace_before_an_xml_declaration(self) -> None:
        """Parse publisher feeds that prepend whitespace before their XML declaration."""
        publisher = PublisherConfig("example", "https://example.com/rss", "example.com", "Example")

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an RSS document with publisher-added leading whitespace."""
            return b" \n\t" + VNEXPRESS_RSS

        self.assertEqual(discover_feed_urls(publisher, 1.0, fetch), ["https://example.com/rss"])

    def test_legacy_tuoitre_namespaces_are_not_active_publishers(self) -> None:
        """Exclude migrated NLD and PLO archives from the active publisher set."""
        self.assertNotIn("nld", PUBLISHERS)
        self.assertNotIn("plo", PUBLISHERS)

    def test_vnexpress_maps_shared_schema_and_keeps_missing_values_null(self) -> None:
        """Map an RSS item while retaining nulls for unavailable social metrics."""
        feed = FeedConfig("vnexpress", "https://vnexpress.net/rss/tin-moi-nhat.rss", "vnexpress.net", "VnExpress")

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return the VnExpress RSS fixture and reject unexpected requests."""
            self.assertEqual(url, feed.url)
            return VNEXPRESS_RSS

        result = collect_feed(feed, 10, 1.0, fetch, lambda: "event-1")
        self.assertEqual(result.items_seen, 1)
        self.assertEqual(len(result.events), 1)
        event = result.events[0]
        self.assertEqual(
            set(event),
            {
                "schema_version",
                "event_id",
                "source",
                "external_id",
                "content_type",
                "url",
                "published_at",
                "collected_at",
                "content",
                "author",
                "metrics",
                "discovery",
                "source_specific",
            },
        )
        self.assertEqual(event["event_id"], "event-1")
        self.assertEqual(event["external_id"], "https://vnexpress.net/story-123.html")
        self.assertEqual(event["published_at"], "2026-10-18T07:03:05Z")
        self.assertEqual(event["content"]["title"], "News á title")
        self.assertEqual(event["content"]["text"], "First & second.")
        self.assertIsNone(event["content"]["tags"])
        self.assertIsNone(event["content"]["language"])
        self.assertEqual(event["content"]["thumbnail_url"], "https://images.example/story.jpg")
        self.assertEqual(event["author"]["external_id"], "vnexpress.net")
        self.assertIsNone(event["metrics"])
        self.assertEqual(event["discovery"]["method"], "rss")
        rss = event["source_specific"]["rss"]
        self.assertEqual(rss["feed_urls"], [feed.url])
        self.assertEqual(len(rss["observations"]), 1)
        self.assertEqual(rss["observations"][0]["title_raw"], "News &amp;aacute; title")
        self.assertEqual(rss["observations"][0]["published_at_source"], "rss_pub_date")
        self.assertEqual(rss["observations"][0]["link_raw"], "https://vnexpress.net/story-123.html?utm_source=rss")
        self.assertIn("<p>", rss["observations"][0]["description_raw"])

    def test_tuoitre_enriches_missing_timezone_only_when_requested(self) -> None:
        """Open an article for publication metadata only when enrichment is enabled."""
        feed = FeedConfig("tuoitre", "https://tuoitre.vn/home.rss", "tuoitre.vn", "Tuổi Trẻ")
        calls: list[str] = []

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Serve one RSS fixture and one article metadata fixture."""
            calls.append(url)
            if url == feed.url:
                return TUOITRE_RSS
            if url == "https://tuoitre.vn/story-456.htm":
                return b'<meta property="article:published_time" content="2026-10-18T20:09:00+07:00">'
            raise AssertionError(f"unexpected URL: {url}")

        without_enrichment = collect_feed(feed, 0, 1.0, fetch, lambda: "event-2")
        self.assertEqual(calls, [feed.url])
        self.assertIsNone(without_enrichment.events[0]["published_at"])

        calls.clear()
        with_enrichment = collect_feed(feed, 0, 1.0, fetch, lambda: "event-3", enrich_article_time=True)
        event = with_enrichment.events[0]
        self.assertEqual(calls, [feed.url, "https://tuoitre.vn/story-456.htm"])
        self.assertEqual(event["published_at"], "2026-10-18T13:09:00Z")
        self.assertEqual(event["content"]["language"], "vi")
        self.assertEqual(event["author"]["display_name"], "Tuổi Trẻ")
        observation = event["source_specific"]["rss"]["observations"][0]
        self.assertEqual(observation["byline"], "Reporter name")
        self.assertEqual(observation["published_at_source"], "article_metadata")

    def test_tuoitre_applies_its_confirmed_source_timezone(self) -> None:
        """Convert a naive Tuổi Trẻ RSS date using its publisher-level timezone."""
        feed = FeedConfig(
            "tuoitre",
            "https://tuoitre.vn/home.rss",
            "tuoitre.vn",
            "Tuổi Trẻ",
            "Asia/Ho_Chi_Minh",
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return the timezone-free Tuổi Trẻ RSS fixture."""
            return TUOITRE_RSS

        event = collect_feed(feed, 1, 1.0, fetch, lambda: "event-source-timezone").events[0]
        self.assertEqual(event["published_at"], "2026-10-18T13:09:00Z")
        observation = event["source_specific"]["rss"]["observations"][0]
        self.assertEqual(observation["published_at_source"], "rss_pub_date_with_source_timezone")

    def test_missing_article_timezone_stays_null(self) -> None:
        """Preserve missing publication time when article metadata is also naive."""
        feed = FeedConfig("tuoitre", "https://tuoitre.vn/home.rss", "tuoitre.vn", "Tuổi Trẻ")

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return a timezone-free article after the timezone-free RSS item."""
            return TUOITRE_RSS if url == feed.url else b'<meta property="article:published_time" content="2026-10-18T20:09:00">'

        result = collect_feed(feed, 1, 1.0, fetch, lambda: "event-4", enrich_article_time=True)
        event = result.events[0]
        self.assertIsNone(event["published_at"])
        self.assertIsNone(event["source_specific"]["rss"]["observations"][0]["published_at_source"])

    def test_same_article_in_one_feed_is_not_emitted_twice(self) -> None:
        """Deduplicate identical RSS entries even when their tracking queries differ."""
        feed = FeedConfig("vnexpress", "https://vnexpress.net/rss/tin-moi-nhat.rss", "vnexpress.net", "VnExpress")
        duplicate = VNEXPRESS_RSS.replace(
            b"</item></channel>",
            b"</item><item><title>Duplicate</title><link>https://vnexpress.net/story-123.html?utm_source=other</link></item></channel>",
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return a feed containing two entries for the same article URL."""
            return duplicate

        result = collect_feed(feed, 0, 1.0, fetch, lambda: "event-5")
        self.assertEqual(result.items_seen, 2)
        self.assertEqual(len(result.events), 1)

    def test_same_article_across_feeds_keeps_all_discovery_observations(self) -> None:
        """Count an article once while retaining every feed that exposed it."""
        publisher = PublisherConfig("vnexpress", "https://vnexpress.net/rss", "vnexpress.net", "VnExpress")
        feed_urls = ["https://vnexpress.net/rss/home.rss", "https://vnexpress.net/rss/world.rss"]
        second_feed = VNEXPRESS_RSS.replace(b"Tin moi nhat", b"World").replace(
            b"</item>", b"<category>World</category></item>"
        )

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return the same article from two publisher feeds."""
            return VNEXPRESS_RSS if url == feed_urls[0] else second_feed

        result = collect_publisher(publisher, feed_urls, 0, 1.0, 2, False, fetch)
        self.assertEqual(result.feeds_collected, 2)
        self.assertEqual(result.feed_failures, 0)
        self.assertEqual(result.item_occurrences, 2)
        self.assertEqual(len(result.events), 1)
        event = result.events[0]
        rss = event["source_specific"]["rss"]
        self.assertEqual(rss["feed_urls"], feed_urls)
        self.assertEqual(len(rss["observations"]), 2)
        self.assertEqual(event["content"]["tags"], ["World"])

    def test_invalid_publisher_url_is_not_used_as_item_identity(self) -> None:
        """Reject a link on another domain while allowing a stable RSS GUID."""
        self.assertIsNone(canonical_article_url("https://other.example/story.htm", "tuoitre.vn"))
        feed = FeedConfig("tuoitre", "https://tuoitre.vn/home.rss", "tuoitre.vn", "Tuổi Trẻ")
        body = b'<rss><channel><item><link>https://other.example/story.htm</link><guid>stable-guid-1</guid></item></channel></rss>'

        def fetch(url: str, timeout: float, max_bytes: int, host: str) -> bytes:
            """Return an RSS item with a foreign link and stable publisher GUID."""
            return body

        event = collect_feed(feed, 1, 1.0, fetch, lambda: "event-6").events[0]
        self.assertEqual(event["external_id"], "stable-guid-1")
        self.assertIsNone(event["url"])
        self.assertEqual(
            canonical_article_url("https://www.tuoitre.vn/story.htm?source=rss", "tuoitre.vn"),
            "https://tuoitre.vn/story.htm",
        )

    def test_rss_date_without_timezone_is_not_assumed_local(self) -> None:
        """Do not invent UTC or Vietnam time for a naive RSS pubDate."""
        self.assertIsNone(parse_rss_time("10/18/2026 8:09:00 PM"))
        self.assertIsNone(parse_rss_time("Sun, 18 Oct 2026 20:09:00"))
        self.assertEqual(
            parse_rss_time("10/18/2026 8:09:00 PM", "Asia/Ho_Chi_Minh"),
            "2026-10-18T13:09:00Z",
        )

    def test_short_numeric_timezone_is_treated_as_an_hour_offset(self) -> None:
        """Interpret a suffix such as +07 as UTC+07:00 rather than seven minutes."""
        self.assertEqual(parse_rss_time("Mon, 19 Oct 2026 13:32:00 +07"), "2026-10-19T06:32:00Z")

    def test_output_is_jsonl_and_atomically_replaces_prior_crawl(self) -> None:
        """Write parseable JSON lines and replace the publisher snapshot."""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "vnexpress.jsonl"
            write_events(path, [{"event_id": "event-1"}])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"event_id": "event-1"})
            write_events(path, [{"event_id": "event-2"}])
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"event_id": "event-2"})
            self.assertEqual(list(path.parent.glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
