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

from scraper_shared.control import PollCancelled, checkpoint
from scraper_shared.diagnostics import (
    copy_diagnostic_context,
    failure_scope,
    log_failure,
)
from scraper_shared.logging import log_event
from trend_contracts import RawPostEvent

from news_scraper.config import PublisherSeed
from news_scraper.parser import host_matches, parse_feed, parse_feed_events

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
    """Summarize feed coverage without retaining already delivered article events."""

    publisher: PublisherSeed
    feeds_discovered: int
    feeds_collected: int
    feed_failures: int
    item_occurrences: int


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
    """Fetch one bounded HTTPS resource and reject cross-host redirects.

    Raises:
        ValueError: The URL is not HTTPS on the publisher's host, a redirect leaves that host,
            or the response is too large.
    """

    # Checked before opening: urllib also serves file: and ftp: URLs, and links come from feeds.
    requested = urlsplit(url)
    if requested.scheme != "https" or not host_matches(requested.hostname, allowed_host):
        raise ValueError(f"refusing non-HTTPS or cross-host URL: {url}")
    request = Request(  # noqa: S310 - scheme and host validated above
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/rss+xml, application/xml, text/xml, text/html",
            "Accept-Encoding": "gzip",
        },
    )
    with urlopen(request, timeout=timeout) as response:  # noqa: S310 - scheme and host validated above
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
    excluded = {
        urlunsplit(("https", parsed.hostname, parsed.path, "", ""))
        for raw_url in publisher.excluded_feed_urls
        for parsed in (urlsplit(raw_url),)
        if parsed.scheme == "https" and parsed.hostname is not None
    }

    def append_feed(raw_url: str, base_url: str) -> None:
        """Validate, normalize, and append one publisher-owned feed URL."""

        parsed = urlsplit(urljoin(base_url, raw_url))
        if parsed.scheme != "https" or not host_matches(parsed.hostname, publisher.publisher_id):
            return
        if parsed.hostname is None:
            return
        normalized = urlunsplit(("https", parsed.hostname, parsed.path, "", ""))
        if normalized in excluded:
            return
        if normalized not in feed_urls:
            feed_urls.append(normalized)

    for configured_url in publisher.feed_urls:
        append_feed(configured_url, configured_url)
    if publisher.rss_index_url is not None:
        body = fetch(publisher.rss_index_url, timeout, MAX_INDEX_BYTES, publisher.publisher_id)
        try:
            parse_feed(body)
        except (ElementTree.ParseError, ValueError):
            # When the index URL is an HTML page (e.g. soha.vn/index.rss or cafef.vn/index.rss),
            # never re-add self-links pointing back to that same HTML page as a feed.
            index_parsed = urlsplit(publisher.rss_index_url)
            if index_parsed.scheme == "https" and index_parsed.hostname is not None:
                excluded.add(urlunsplit(("https", index_parsed.hostname, index_parsed.path, "", "")))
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

    with failure_scope("news", "navigation", target_id=publisher.publisher_id, timeout_seconds=timeout):
        body = fetch(feed_url, timeout, MAX_FEED_BYTES, publisher.publisher_id)
    with failure_scope("news", "parse", target_id=publisher.publisher_id):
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
    *,
    on_feed: Callable[[FeedResult], None],
) -> PublisherResult:
    """Deliver each completed feed on the owner thread, then return coverage counters.

    on_feed handles publication/deduplication and may raise a delivery error,
    which aborts collection without retry. Outstanding requests remain bounded
    by workers and their existing timeouts; pause/cancel is acknowledged only
    after the current wave has drained.
    """

    collected = failures = item_occurrences = 0
    with ThreadPoolExecutor(max_workers=min(workers, len(feed_urls))) as executor:
        for offset in range(0, len(feed_urls), workers):
            try:
                checkpoint()
            except PollCancelled:
                break
            futures = {
                executor.submit(copy_diagnostic_context().run, collect_feed, publisher, url, limit_per_feed, timeout, fetch): url
                for url in feed_urls[offset:offset + workers]
            }
            for future in as_completed(futures):
                feed_url = futures.pop(future)
                try:
                    result = future.result()
                except (OSError, ValueError, ElementTree.ParseError) as error:
                    log_failure(error, source="news", stage="collection", poll_id=poll_id,
                                target_id=publisher.publisher_id, error_code="FEED_FAILED", timeout_seconds=timeout)
                    failures += 1
                    log_event(logger, logging.ERROR, "feed_failed", source="news", poll_id=poll_id,
                              target_id=feed_url, error_code=type(error).__name__)
                    continue
                collected += 1
                item_occurrences += len(result.events)
                # Delivery errors must not be classified as fetch/parse failures.
                on_feed(result)

    return PublisherResult(publisher, len(feed_urls), collected, failures, item_occurrences)
