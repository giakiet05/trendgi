"""Collect official Vietnamese news RSS feeds into the shared event format."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
from html import unescape
from html.parser import HTMLParser
import json
import logging
from pathlib import Path
import re
from typing import Callable
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.etree import ElementTree
from zoneinfo import ZoneInfo


MAX_INDEX_BYTES = 3_000_000
MAX_FEED_BYTES = 2_000_000
MAX_ARTICLE_BYTES = 1_000_000
USER_AGENT = "NewsRSSExperiment/0.3 (academic RSS reader)"


@dataclass(frozen=True)
class PublisherConfig:
    """Describe one active publisher and its official RSS discovery inputs."""

    name: str
    rss_index_url: str | None
    publisher_id: str
    publisher_name: str
    feed_urls: tuple[str, ...] = ()
    default_timezone: str | None = None
    feed_path_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True)
class FeedConfig:
    """Identify one RSS feed and its stable publishing channel."""

    name: str
    url: str
    publisher_id: str
    publisher_name: str
    default_timezone: str | None = None


@dataclass(frozen=True)
class FeedResult:
    """Hold normalized events and the number of entries seen in one feed."""

    url: str
    items_seen: int
    events: list[dict[str, object]]


@dataclass(frozen=True)
class PublisherResult:
    """Summarize a complete publisher crawl after cross-feed deduplication."""

    publisher: PublisherConfig
    feeds_discovered: int
    feeds_collected: int
    feed_failures: int
    item_occurrences: int
    events: list[dict[str, object]]


PUBLISHERS = {
    "vnexpress": PublisherConfig("vnexpress", "https://vnexpress.net/rss", "vnexpress.net", "VnExpress"),
    "tuoitre": PublisherConfig(
        "tuoitre", "https://tuoitre.vn/rss.htm", "tuoitre.vn", "Tuổi Trẻ", default_timezone="Asia/Ho_Chi_Minh"
    ),
    "thanhnien": PublisherConfig("thanhnien", "https://thanhnien.vn/rss.html", "thanhnien.vn", "Thanh Niên"),
    "dantri": PublisherConfig("dantri", "https://dantri.com.vn/rss.htm", "dantri.com.vn", "Dân Trí"),
    "tienphong": PublisherConfig(
        "tienphong", None, "tienphong.vn", "Tiền Phong", ("https://tienphong.vn/rss/home.rss",)
    ),
    "nhandan": PublisherConfig(
        "nhandan", None, "nhandan.vn", "Nhân Dân", ("https://nhandan.vn/rss/home.rss",)
    ),
    "qdnd": PublisherConfig("qdnd", "https://www.qdnd.vn/rss", "qdnd.vn", "Quân đội nhân dân"),
    "vietnamplus": PublisherConfig(
        "vietnamplus", None, "vietnamplus.vn", "VietnamPlus", ("https://www.vietnamplus.vn/rss/home.rss",)
    ),
    "vietnamnet": PublisherConfig(
        "vietnamnet", None, "vietnamnet.vn", "VietNamNet", ("https://vietnamnet.vn/home.rss",)
    ),
    "infonet": PublisherConfig("infonet", "https://infonet.vietnamnet.vn/rss", "infonet.vietnamnet.vn", "Infonet"),
    "bnews": PublisherConfig("bnews", "https://bnews.vn/rss.html", "bnews.vn", "Bnews"),
    "vneconomy": PublisherConfig("vneconomy", "https://vneconomy.vn/rss.html", "vneconomy.vn", "VnEconomy"),
    "vov": PublisherConfig("vov", None, "vov.vn", "VOV", ("https://vov.vn/rss/",)),
    "vtv": PublisherConfig("vtv", "https://vtv.vn/rss.htm", "vtv.vn", "VTV"),
    "suckhoedoisong": PublisherConfig(
        "suckhoedoisong", None, "suckhoedoisong.vn", "Sức khỏe và Đời sống", ("https://suckhoedoisong.vn/rss",)
    ),
    "congthuong": PublisherConfig("congthuong", "https://congthuong.vn/rss", "congthuong.vn", "Báo Công Thương"),
    "hanoimoi": PublisherConfig(
        "hanoimoi", "https://hanoimoi.vn/rss", "hanoimoi.vn", "Hà Nội Mới", feed_path_prefixes=("/rss/",)
    ),
    "sggp": PublisherConfig(
        "sggp", None, "sggp.org.vn", "Sài Gòn Giải Phóng", ("https://www.sggp.org.vn/rss/home.rss",)
    ),
    "cand": PublisherConfig("cand", None, "cand.vn", "Công an Nhân dân", ("https://cand.vn/rss/home.rss",)),
    "giaoducthoidai": PublisherConfig(
        "giaoducthoidai", None, "giaoducthoidai.vn", "Giáo dục và Thời đại", ("https://giaoducthoidai.vn/rss/home.rss",)
    ),
    "baodautu": PublisherConfig(
        "baodautu", "https://baodautu.vn/rssMain.html", "baodautu.vn", "Báo Đầu Tư"
    ),
    "cafef": PublisherConfig("cafef", "https://cafef.vn/index.rss", "cafef.vn", "CafeF"),
    "soha": PublisherConfig("soha", "https://soha.vn/index.rss", "soha.vn", "Soha"),
    "kenh14": PublisherConfig("kenh14", None, "kenh14.vn", "Kenh14", ("https://kenh14.vn/rss/home.rss",)),
    "nguoiduatin": PublisherConfig(
        "nguoiduatin", "https://www.nguoiduatin.vn/rss.html", "nguoiduatin.vn", "Người Đưa Tin Pháp Luật"
    ),
    "vietnamnews": PublisherConfig("vietnamnews", "https://vietnamnews.vn/rss", "vietnamnews.vn", "Viet Nam News"),
}


class RssIndexParser(HTMLParser):
    """Extract link targets from a publisher's official RSS index page."""

    def __init__(self) -> None:
        """Initialize an ordered buffer of link targets."""
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture each anchor href for later validation against the publisher."""
        if tag != "a":
            return
        href = dict(attrs).get("href")
        if href:
            self.links.append(href)


class SummaryParser(HTMLParser):
    """Extract visible summary text and the first image from RSS HTML."""

    def __init__(self) -> None:
        """Initialize buffers for text and the first image URL."""
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.image_url: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture the first image source, if the summary contains one."""
        if tag == "img" and self.image_url is None:
            self.image_url = dict(attrs).get("src")

    def handle_data(self, data: str) -> None:
        """Collect visible text nodes for the article summary."""
        self.parts.append(data)

    def text(self) -> str | None:
        """Return whitespace-normalized summary text or None when absent."""
        normalized = re.sub(r"\s+", " ", decode_html_entities(" ".join(self.parts))).strip(" -\u2013\u2014")
        return normalized or None


class PublicationParser(HTMLParser):
    """Read an explicit publication timestamp from article HTML metadata."""

    def __init__(self) -> None:
        """Initialize the timestamp buffer before parsing an article page."""
        super().__init__(convert_charrefs=True)
        self.value: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture article publication metadata without inferring a timezone."""
        if self.value is not None or tag not in {"meta", "time"}:
            return
        fields = dict(attrs)
        if tag == "meta" and fields.get("property") == "article:published_time":
            self.value = fields.get("content")
        elif tag == "time" and fields.get("itemprop") == "datePublished":
            self.value = fields.get("datetime")


def log_event(level: int, event: str, **fields: object) -> None:
    """Write a structured diagnostic event without including article bodies."""
    logging.log(level, json.dumps({"event": event, **fields}, ensure_ascii=False))


def normalized_hostname(hostname: str | None) -> str | None:
    """Normalize an HTTP hostname so its optional www alias has one identity."""
    if hostname is None:
        return None
    return hostname.lower().removeprefix("www.")


def host_matches(actual_host: str | None, publisher_id: str) -> bool:
    """Return whether a response host is the publisher or its www alias."""
    return normalized_hostname(actual_host) == normalized_hostname(publisher_id)


def fetch_url(url: str, timeout: float, max_bytes: int, allowed_host: str) -> bytes:
    """Fetch one bounded HTTPS resource and reject redirects outside its publisher."""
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
        except gzip.BadGzipFile as exc:
            raise ValueError(f"invalid gzip response: {url}") from exc
        if len(data) > max_bytes:
            raise ValueError(f"decompressed response exceeds {max_bytes} bytes: {url}")
    return data


def discover_feed_urls(
    publisher: PublisherConfig,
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
        hostname = parsed.hostname
        if hostname is None:
            return
        normalized = urlunsplit(("https", hostname, parsed.path, "", ""))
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
                if not is_rss_file and not matches_prefix:
                    continue
                append_feed(raw_link, publisher.rss_index_url)
        else:
            append_feed(publisher.rss_index_url, publisher.rss_index_url)

    if not feed_urls:
        raise ValueError(f"no RSS feeds found for {publisher.name}")
    return feed_urls


def element_text(parent: ElementTree.Element, tag: str) -> str | None:
    """Return stripped RSS element text or None when it is missing or blank."""
    value = parent.findtext(tag)
    if value is None:
        return None
    return value.strip() or None


def decode_html_entities(value: str) -> str:
    """Decode nested HTML entities emitted by feeds while bounding normalization work."""
    decoded = value
    for _ in range(3):
        candidate = unescape(decoded)
        if candidate == decoded:
            break
        decoded = candidate
    return decoded


def canonical_article_url(raw: str | None, publisher_id: str) -> str | None:
    """Accept a publisher article URL and remove query or fragment tracking data."""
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
    """Parse standard RSS dates and the known Tuổi Trẻ date representation."""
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
    """Parse an RSS date, applying only an explicitly configured source timezone."""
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
    """Describe whether an RSS timestamp was explicit or used source configuration."""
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
    """Read an aware article publication timestamp from HTML metadata."""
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
    root = ElementTree.fromstring(body.lstrip())
    if root.tag != "rss":
        raise ValueError(f"expected RSS root, got {root.tag}")
    channel = root.find("channel")
    if channel is None:
        raise ValueError("RSS channel is missing")
    return channel


def image_from_item(item: ElementTree.Element, summary_image: str | None) -> str | None:
    """Prefer an image enclosure and fall back to an image in the summary."""
    enclosure = item.find("enclosure")
    if enclosure is not None and (enclosure.get("type") or "").startswith("image/"):
        candidate = enclosure.get("url")
    else:
        candidate = summary_image
    if candidate and urlsplit(candidate).scheme == "https":
        return candidate
    return None


def new_event_id() -> str:
    """Generate a fresh identifier for one collected event."""
    return uuid4().hex


def collect_feed(
    feed: FeedConfig,
    limit_per_feed: int,
    timeout: float,
    fetch: Callable[[str, float, int, str], bytes] = fetch_url,
    event_id_factory: Callable[[], str] = new_event_id,
    enrich_article_time: bool = False,
) -> FeedResult:
    """Fetch one RSS feed and map its entries to shared schema version one."""
    channel = parse_feed(fetch(feed.url, timeout, MAX_FEED_BYTES, feed.publisher_id))
    collected_at = utc_iso(datetime.now(timezone.utc))
    feed_language = element_text(channel, "language")
    language = feed_language.split("-", 1)[0].lower() if feed_language else None
    feed_title = element_text(channel, "title")
    all_items = channel.findall("item")
    items = all_items[:limit_per_feed] if limit_per_feed else all_items
    events: list[dict[str, object]] = []
    seen_ids: set[str] = set()

    for item in items:
        raw_link = element_text(item, "link")
        raw_guid = element_text(item, "guid")
        raw_description = element_text(item, "description")
        article_url = canonical_article_url(raw_link, feed.publisher_id)
        external_id = article_url or raw_guid
        if external_id is None:
            log_event(logging.WARNING, "item_skipped_missing_identity", publisher=feed.name, feed=feed.url, title=element_text(item, "title"))
            continue
        if external_id in seen_ids:
            continue
        seen_ids.add(external_id)

        raw_pub_date = element_text(item, "pubDate")
        published_at = parse_rss_time(raw_pub_date, feed.default_timezone)
        published_at_source = rss_publication_source(raw_pub_date, feed.default_timezone) if published_at else None
        if enrich_article_time and published_at is None and article_url is not None:
            try:
                published_at = parse_article_time(fetch(article_url, timeout, MAX_ARTICLE_BYTES, feed.publisher_id))
                if published_at is not None:
                    published_at_source = "article_metadata"
            except (OSError, ValueError) as exc:
                log_event(logging.WARNING, "article_time_fetch_failed", publisher=feed.name, url=article_url, error=str(exc))

        summary = SummaryParser()
        summary.feed(raw_description or "")
        categories = [value for category in item.findall("category") if (value := (category.text or "").strip())]
        observation = {
            "feed_url": feed.url,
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
        events.append(
            {
                "schema_version": 1,
                "event_id": event_id_factory(),
                "source": "news",
                "external_id": external_id,
                "content_type": "article",
                "url": article_url,
                "published_at": published_at,
                "collected_at": collected_at,
                "content": {
                    "title": decode_html_entities(element_text(item, "title") or "") or None,
                    "text": summary.text(),
                    "tags": categories or None,
                    "language": language,
                    "thumbnail_url": image_from_item(item, summary.image_url),
                    "duration_seconds": None,
                },
                "author": {
                    "external_id": feed.publisher_id,
                    "username": None,
                    "display_name": feed.publisher_name,
                    "followers": None,
                    "verified": None,
                },
                "metrics": None,
                "discovery": {"method": "rss", "scope": "seed", "target": feed.url, "query": None},
                "source_specific": {"rss": {"feed_urls": [feed.url], "observations": [observation]}},
            }
        )
    return FeedResult(feed.url, len(items), events)


def merge_event(existing: dict[str, object], incoming: dict[str, object]) -> None:
    """Merge another feed occurrence into one normalized publisher item."""
    existing_rss = existing["source_specific"]["rss"]
    incoming_rss = incoming["source_specific"]["rss"]
    for feed_url in incoming_rss["feed_urls"]:
        if feed_url not in existing_rss["feed_urls"]:
            existing_rss["feed_urls"].append(feed_url)
    existing_rss["observations"].extend(incoming_rss["observations"])

    if existing["published_at"] is None and incoming["published_at"] is not None:
        existing["published_at"] = incoming["published_at"]
    for field in ("title", "text", "language", "thumbnail_url"):
        if existing["content"][field] is None and incoming["content"][field] is not None:
            existing["content"][field] = incoming["content"][field]
    existing_tags = existing["content"]["tags"] or []
    incoming_tags = incoming["content"]["tags"] or []
    merged_tags = list(dict.fromkeys([*existing_tags, *incoming_tags]))
    existing["content"]["tags"] = merged_tags or None


def collect_publisher(
    publisher: PublisherConfig,
    feed_urls: list[str],
    limit_per_feed: int,
    timeout: float,
    workers: int,
    enrich_article_time: bool,
    fetch: Callable[[str, float, int, str], bytes] = fetch_url,
) -> PublisherResult:
    """Collect all discovered feeds concurrently and deduplicate their articles."""
    results: list[FeedResult] = []
    failures = 0

    def collect_one(feed_url: str) -> FeedResult:
        """Build a feed configuration and collect one publisher feed."""
        feed = FeedConfig(
            publisher.name,
            feed_url,
            publisher.publisher_id,
            publisher.publisher_name,
            publisher.default_timezone,
        )
        return collect_feed(feed, limit_per_feed, timeout, fetch=fetch, enrich_article_time=enrich_article_time)

    with ThreadPoolExecutor(max_workers=min(workers, len(feed_urls))) as executor:
        futures = {executor.submit(collect_one, feed_url): feed_url for feed_url in feed_urls}
        for future in as_completed(futures):
            feed_url = futures[future]
            try:
                results.append(future.result())
            except (OSError, ValueError, ElementTree.ParseError) as exc:
                failures += 1
                log_event(logging.ERROR, "feed_failed", publisher=publisher.name, feed=feed_url, error=str(exc))

    unique: dict[str, dict[str, object]] = {}
    item_occurrences = 0
    for result in sorted(results, key=lambda value: value.url):
        item_occurrences += len(result.events)
        for event in result.events:
            identity = str(event["external_id"])
            if identity in unique:
                merge_event(unique[identity], event)
            else:
                unique[identity] = event
    events = sorted(
        unique.values(),
        key=lambda event: (event["published_at"] is not None, event["published_at"] or "", str(event["external_id"])),
        reverse=True,
    )
    return PublisherResult(publisher, len(feed_urls), len(results), failures, item_occurrences, events)


def write_events(path: Path, events: list[dict[str, object]]) -> None:
    """Atomically replace one publisher JSONL file with the current crawl result."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            for event in events:
                output.write(json.dumps(event, ensure_ascii=False) + "\n")
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def main() -> int:
    """Discover, collect, deduplicate, and write selected publisher RSS feeds."""
    parser = argparse.ArgumentParser(description="Collect official Vietnamese RSS feeds into publisher JSONL files")
    parser.add_argument("--publisher", action="append", choices=sorted(PUBLISHERS), help="Publisher to collect; repeat to select multiple. Default: all")
    parser.add_argument("--limit-per-feed", type=int, default=0, help="Maximum items per feed; 0 means every item (default: 0)")
    parser.add_argument("--workers", type=int, default=8, help="Concurrent RSS requests per publisher (default: 8)")
    parser.add_argument("--timeout", type=float, default=20, help="HTTP timeout in seconds (default: 20)")
    parser.add_argument("--output-dir", type=Path, default=Path("output"), help="Directory for publisher JSONL files")
    parser.add_argument("--enrich-article-time", action="store_true", help="Open article pages when RSS pubDate has no timezone")
    args = parser.parse_args()
    if args.limit_per_feed < 0 or args.workers < 1 or args.timeout <= 0:
        parser.error("--limit-per-feed cannot be negative; --workers and --timeout must be positive")

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    selected = list(dict.fromkeys(args.publisher or PUBLISHERS.keys()))
    failed_publishers = 0
    incomplete_publishers = 0
    for publisher_name in selected:
        publisher = PUBLISHERS[publisher_name]
        try:
            feed_urls = discover_feed_urls(publisher, args.timeout)
            result = collect_publisher(
                publisher,
                feed_urls,
                args.limit_per_feed,
                args.timeout,
                args.workers,
                args.enrich_article_time,
            )
            if not result.events:
                raise ValueError("no normalized articles collected")
            output_path = args.output_dir / f"{publisher.name}.jsonl"
            write_events(output_path, result.events)
            if result.feed_failures:
                incomplete_publishers += 1
            log_event(
                logging.INFO,
                "publisher_completed",
                publisher=publisher.name,
                output=str(output_path),
                feeds_discovered=result.feeds_discovered,
                feeds_collected=result.feeds_collected,
                feed_failures=result.feed_failures,
                item_occurrences=result.item_occurrences,
                unique_items=len(result.events),
                duplicate_occurrences=result.item_occurrences - len(result.events),
            )
        except (OSError, ValueError, ElementTree.ParseError) as exc:
            failed_publishers += 1
            log_event(logging.ERROR, "publisher_failed", publisher=publisher.name, error=str(exc))

    log_event(
        logging.INFO,
        "run_completed",
        publishers=len(selected),
        failed_publishers=failed_publishers,
        incomplete_publishers=incomplete_publishers,
    )
    return 1 if failed_publishers or incomplete_publishers else 0


if __name__ == "__main__":
    raise SystemExit(main())
