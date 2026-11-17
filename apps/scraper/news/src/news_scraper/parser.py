"""Parse RSS documents into the shared raw-post event contract.

The parsing and normalization rules are adapted from
``apps/experiments/news/news_experiment.py`` after its live feasibility run.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from typing import Callable, cast
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid7
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from trend_contracts import (
    RAW_POST_SCHEMA_VERSION,
    ContentType,
    DiscoveryMethod,
    DiscoveryScope,
    RawPostEvent,
    Source,
)

from news_scraper.config import PublisherSeed


class SummaryParser(HTMLParser):
    """Extract visible summary text and the first image from RSS HTML."""

    def __init__(self) -> None:
        """Initialize text and image buffers for one RSS description."""

        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.image_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture the first image source from a summary."""

        if tag == "img" and self.image_url is None:
            self.image_url = dict(attrs).get("src")

    def handle_data(self, data: str) -> None:
        """Collect visible text nodes from a summary."""

        self.parts.append(data)

    def text(self) -> str | None:
        """Return normalized visible summary text or null when empty."""

        normalized = re.sub(r"\s+", " ", decode_html_entities(" ".join(self.parts))).strip(" -\u2013\u2014")
        return normalized or None


class PublicationParser(HTMLParser):
    """Read an explicit publication timestamp from article metadata."""

    def __init__(self) -> None:
        """Initialize the publication timestamp buffer."""

        super().__init__(convert_charrefs=True)
        self.value: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture a supported article publication metadata field."""

        if self.value is not None or tag not in {"meta", "time"}:
            return
        fields = dict(attrs)
        if tag == "meta" and fields.get("property") == "article:published_time":
            self.value = fields.get("content")
        elif tag == "time" and fields.get("itemprop") == "datePublished":
            self.value = fields.get("datetime")


def normalized_hostname(hostname: str | None) -> str | None:
    """Normalize a hostname so its optional www alias has one identity."""

    if hostname is None:
        return None
    return hostname.lower().removeprefix("www.")


def host_matches(actual_host: str | None, publisher_id: str) -> bool:
    """Return whether a host belongs to the configured publisher."""

    return normalized_hostname(actual_host) == normalized_hostname(publisher_id)


def element_text(parent: ElementTree.Element, tag: str) -> str | None:
    """Return stripped RSS element text or null when absent."""

    value = parent.findtext(tag)
    if value is None:
        return None
    return value.strip() or None


def decode_html_entities(value: str) -> str:
    """Decode nested HTML entities while bounding normalization work."""

    decoded = value
    for _ in range(3):
        candidate = unescape(decoded)
        if candidate == decoded:
            break
        decoded = candidate
    return decoded


def canonical_article_url(raw: str | None, publisher_id: str) -> str | None:
    """Accept a publisher HTTPS article URL and remove tracking data."""

    if raw is None:
        return None
    parsed = urlsplit(raw)
    if parsed.scheme != "https" or not host_matches(parsed.hostname, publisher_id) or not parsed.path or parsed.username:
        return None
    return urlunsplit(("https", normalized_hostname(publisher_id) or publisher_id, parsed.path, "", ""))


def utc_iso(value: datetime) -> str:
    """Convert a timezone-aware datetime to a UTC ISO 8601 string."""

    if value.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_rss_datetime(raw: str) -> datetime | None:
    """Parse standard RSS dates and the observed Tuổi Trẻ representation."""

    normalized = re.sub(r"\s+", " ", raw).strip()
    normalized = re.sub(r"([+-]\d{2})$", r"\g<1>00", normalized)
    try:
        return parsedate_to_datetime(normalized)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        return datetime.strptime(normalized, "%m/%d/%Y %I:%M:%S %p")
    except ValueError:
        return None


def parse_rss_time(raw: str | None, default_timezone: str | None = None) -> str | None:
    """Parse RSS time and apply only an explicitly configured timezone."""

    if raw is None:
        return None
    parsed = parse_rss_datetime(raw)
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        if default_timezone is None:
            return None
        parsed = parsed.replace(tzinfo=ZoneInfo(default_timezone))
    return utc_iso(parsed)


def rss_publication_source(raw: str | None, default_timezone: str | None) -> str | None:
    """Describe how an RSS publication timestamp became trustworthy."""

    if raw is None:
        return None
    parsed = parse_rss_datetime(raw)
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        return "rss_pub_date"
    if default_timezone is not None:
        return "rss_pub_date_with_source_timezone"
    return None


def parse_article_time(body: bytes) -> str | None:
    """Read a timezone-aware publication timestamp from article HTML."""

    parser = PublicationParser()
    parser.feed(body.decode("utf-8", errors="replace"))
    if parser.value is None:
        return None
    try:
        return utc_iso(datetime.fromisoformat(unescape(parser.value)))
    except ValueError:
        return None


def parse_feed(body: bytes) -> ElementTree.Element:
    """Validate an RSS document and return its channel element."""

    root = ElementTree.fromstring(body.lstrip())  # noqa: S314 - expat >= 2.4.1 blocks entity expansion; ElementTree resolves no external entities
    if root.tag != "rss":
        raise ValueError(f"expected RSS root, got {root.tag}")
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS channel is missing")
    return channel


def image_from_item(item: ElementTree.Element, summary_image: str | None) -> str | None:
    """Prefer an image enclosure and fall back to a summary image."""

    enclosure = item.find("enclosure")
    candidate = enclosure.get("url") if enclosure is not None and (enclosure.get("type") or "").startswith("image/") else summary_image
    if candidate and urlsplit(candidate).scheme == "https":
        return candidate
    return None


def new_event_id() -> str:
    """Generate a UUIDv7 identity for one collection observation."""

    return str(uuid7())


def parse_feed_events(
    seed: PublisherSeed,
    feed_url: str,
    body: bytes,
    limit: int,
    fetch_article: Callable[[str], bytes] | None = None,
    event_id_factory: Callable[[], str] = new_event_id,
) -> tuple[int, list[RawPostEvent]]:
    """Map a fetched RSS document to validated-contract-shaped events."""

    channel = parse_feed(body)
    collected_at = utc_iso(datetime.now(timezone.utc))
    feed_language = element_text(channel, "language")
    language = feed_language.split("-", 1)[0].lower() if feed_language else None
    feed_title = element_text(channel, "title")
    all_items = channel.findall("item")
    items = all_items[:limit] if limit else all_items
    events: list[RawPostEvent] = []
    seen_ids: set[str] = set()

    for item in items:
        raw_link = element_text(item, "link")
        raw_guid = element_text(item, "guid")
        article_url = canonical_article_url(raw_link, seed.publisher_id) or canonical_article_url(raw_guid, seed.publisher_id)
        if article_url is None or article_url in seen_ids:
            continue
        seen_ids.add(article_url)
        raw_description = element_text(item, "description")
        raw_pub_date = element_text(item, "pubDate")
        published_at = parse_rss_time(raw_pub_date, seed.default_timezone)
        published_at_source = rss_publication_source(raw_pub_date, seed.default_timezone) if published_at else None
        if published_at is None and fetch_article is not None:
            published_at = parse_article_time(fetch_article(article_url))
            if published_at is not None:
                published_at_source = "article_metadata"
        summary = SummaryParser()
        summary.feed(raw_description or "")
        categories = [value for category in item.findall("category") if (value := (category.text or "").strip())]
        events.append(
            RawPostEvent(
                schema_version=RAW_POST_SCHEMA_VERSION,
                event_id=event_id_factory(),
                source=Source.NEWS,
                external_id=article_url,
                content_type=ContentType.ARTICLE,
                url=article_url,
                published_at=published_at,
                collected_at=collected_at,
                content={
                    "title": decode_html_entities(element_text(item, "title") or "") or None,
                    "text": summary.text(),
                    "tags": categories or None,
                    "language": language,
                    "thumbnail_url": image_from_item(item, summary.image_url),
                    "duration_seconds": None,
                    "media": None, "media_completeness": "UNKNOWN",
                },
                author={
                    "external_id": seed.publisher_id,
                    "username": None,
                    "display_name": seed.publisher_name,
                    "followers": None,
                    "verified": None,
                },
                metrics=None,
                discovery={
                    "method": DiscoveryMethod.RSS,
                    "scope": DiscoveryScope.SEED,
                    "target": feed_url,
                    "query": None,
                },
                source_specific={
                    "rss": {
                        "feed_urls": [feed_url],
                        "observations": [
                            {
                                "feed_url": feed_url,
                                "feed_title": feed_title,
                                "feed_language": feed_language,
                                "title_raw": element_text(item, "title"),
                                "guid": raw_guid,
                                "link_raw": raw_link,
                                "description_raw": raw_description,
                                "pub_date_raw": raw_pub_date,
                                "byline": element_text(item, "author"),
                                "published_at_source": published_at_source,
                            }
                        ],
                    }
                },
            )
        )
    return len(items), events


def merge_event(existing: RawPostEvent, incoming: RawPostEvent) -> None:
    """Merge another RSS occurrence into one publisher item event."""

    existing_rss = cast(dict[str, object], existing["source_specific"]["rss"])
    incoming_rss = cast(dict[str, object], incoming["source_specific"]["rss"])
    existing_urls = cast(list[str], existing_rss["feed_urls"])
    for feed_url in cast(list[str], incoming_rss["feed_urls"]):
        if feed_url not in existing_urls:
            existing_urls.append(feed_url)
    cast(list[object], existing_rss["observations"]).extend(cast(list[object], incoming_rss["observations"]))
    if existing["published_at"] is None and incoming["published_at"] is not None:
        existing["published_at"] = incoming["published_at"]
    for field in ("title", "text", "language", "thumbnail_url"):
        if existing["content"][field] is None and incoming["content"][field] is not None:
            existing["content"][field] = incoming["content"][field]
    tags = list(dict.fromkeys([*(existing["content"]["tags"] or []), *(incoming["content"]["tags"] or [])]))
    existing["content"]["tags"] = tags or None
