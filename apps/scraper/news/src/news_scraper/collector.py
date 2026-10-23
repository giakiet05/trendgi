"""Discover and collect bounded official RSS feeds for configured publishers.

The network limits, same-host checks, feed discovery, concurrency, and
deduplication are adapted from ``apps/experiments/news/news_experiment.py``.
"""

from __future__ import annotations

import gzip
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from trend_contracts import RawPostEvent

from news_scraper.config import PublisherSeed
from news_scraper.parser import host_matches, merge_event, parse_feed, parse_feed_events
from scraper_shared.logging import log_event


MAX_INDEX_BYTES = 3_000_000
MAX_FEED_BYTES = 2_000_000
MAX_ARTICLE_BYTES = 1_000_000
USER_AGENT = "TrendNewsScraper/0.1 (academic RSS reader)"


@dataclass(frozen=True, slots=True)
class FeedResult:
    """Hold normalized events and item count observed in one RSS feed."""

    url: str
    items_seen: int
    events: list[RawPostEvent]


@dataclass(frozen=True, slots=True)
class PublisherResult:
    """Summarize a publisher crawl after cross-feed deduplication."""

    publisher: PublisherSeed
    feeds_discovered: int
    feeds_collected: int
    feed_failures: int
    item_occurrences: int
    events: list[RawPostEvent]


class RssIndexParser(HTMLParser):
    """Extract link targets from a publisher's official RSS index page."""

    def __init__(self) -> None:
        """Initialize an ordered link buffer."""

        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture each anchor href for validation against the publisher."""

        if tag == "a" and (href := dict(attrs).get("href")):
            self.links.append(href)


def fetch_url(url: str, timeout: float, max_bytes: int, allowed_host: str) -> bytes:
    """Fetch one bounded HTTPS resource and reject cross-host redirects."""

    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, text/html",
            "Accept-Encoding": "gzip",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        actual = urlsplit(response.geturl())
        if actual.scheme != "https" or not host_matches(actual.hostname, allowed_host):
            raise ValueError(f"unexpected redirect host for {url}: {actual.hostname}")
        content_encoding = response.headers.get("Content-Encoding", "").lower()
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"response exceeds {max_bytes} bytes: {url}")
    if content_encoding == "gzip":
        try:
            data = gzip.decompress(data)
        except gzip.BadGzipFile as error:
            raise ValueError(f"invalid gzip response: {url}") from error
        if len(data) > max_bytes:
            raise ValueError(f"decompressed response exceeds {max_bytes} bytes: {url}")
    return data


def discover_feed_urls(
    publisher: PublisherSeed,
    timeout: float,
    fetch: Callable[[str, float, int, str], bytes] = fetch_url,
) -> list[str]:
    """Resolve configured feeds and same-publisher links from an RSS index."""

    feed_urls: list[str] = []

    def append_feed(raw_url: str, base_url: str) -> None:
        """Validate, normalize, and append one publisher-owned feed URL."""

        parsed = urlsplit(urljoin(base_url, raw_url))
        if parsed.scheme != "https" or not host_matches(parsed.hostname, publisher.publisher_id):
            return
        if parsed.hostname is None:
            return
        normalized = urlunsplit(("https", parsed.hostname, parsed.path, "", ""))
        if normalized not in feed_urls:
            feed_urls.append(normalized)

    for configured_url in publisher.feed_urls:
        append_feed(configured_url, configured_url)
    if publisher.rss_index_url is not None:
        body = fetch(publisher.rss_index_url, timeout, MAX_INDEX_BYTES, publisher.publisher_id)
        try:
            parse_feed(body)
        except (ElementTree.ParseError, ValueError):
            parser = RssIndexParser()
            parser.feed(body.decode("utf-8", errors="replace"))
            for raw_link in parser.links:
                parsed = urlsplit(urljoin(publisher.rss_index_url, raw_link))
                is_rss_file = parsed.path.lower().endswith(".rss")
                matches_prefix = any(parsed.path.startswith(prefix) for prefix in publisher.feed_path_prefixes)
                if is_rss_file or matches_prefix:
                    append_feed(raw_link, publisher.rss_index_url)
        else:
            append_feed(publisher.rss_index_url, publisher.rss_index_url)
    if not feed_urls:
        raise ValueError(f"no RSS feeds found for {publisher.name}")
    return feed_urls


def collect_feed(
    publisher: PublisherSeed,
    feed_url: str,
    limit_per_feed: int,
    timeout: float,
    fetch: Callable[[str, float, int, str], bytes] = fetch_url,
) -> FeedResult:
    """Fetch one feed and map its items through the proven experiment parser."""

    body = fetch(feed_url, timeout, MAX_FEED_BYTES, publisher.publisher_id)
    items_seen, events = parse_feed_events(publisher, feed_url, body, limit_per_feed)
    return FeedResult(feed_url, items_seen, events)


def collect_publisher(
    publisher: PublisherSeed,
    feed_urls: list[str],
    limit_per_feed: int,
    timeout: float,
    workers: int,
    logger: logging.Logger,
    poll_id: str,
    fetch: Callable[[str, float, int, str], bytes] = fetch_url,
) -> PublisherResult:
    """Collect publisher feeds concurrently and deduplicate their articles."""

    results: list[FeedResult] = []
    failures = 0
    with ThreadPoolExecutor(max_workers=min(workers, len(feed_urls))) as executor:
        futures = {
            executor.submit(collect_feed, publisher, feed_url, limit_per_feed, timeout, fetch): feed_url
            for feed_url in feed_urls
        }
        for future in as_completed(futures):
            feed_url = futures[future]
            try:
                results.append(future.result())
            except (OSError, ValueError, ElementTree.ParseError) as error:
                failures += 1
                log_event(
                    logger,
                    logging.ERROR,
                    "feed_failed",
                    source="news",
                    poll_id=poll_id,
                    target_id=feed_url,
                    error_code=type(error).__name__,
                )

    unique: dict[str, RawPostEvent] = {}
    item_occurrences = 0
    for result in sorted(results, key=lambda value: value.url):
        item_occurrences += len(result.events)
        for event in result.events:
            identity = event["external_id"]
            if identity in unique:
                merge_event(unique[identity], event)
            else:
                unique[identity] = event
    events = sorted(
        unique.values(),
        key=lambda event: (event["published_at"] is not None, event["published_at"] or "", event["external_id"]),
        reverse=True,
    )
    return PublisherResult(
        publisher=publisher,
        feeds_discovered=len(feed_urls),
        feeds_collected=len(results),
        feed_failures=failures,
        item_occurrences=item_occurrences,
        events=events,
    )
