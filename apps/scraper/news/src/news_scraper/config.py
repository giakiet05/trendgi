"""Load and validate News scraper environment settings and publisher seeds."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


@dataclass(frozen=True, slots=True)
class PublisherSeed:
    """Describe one publisher and its official RSS discovery inputs."""

    name: str
    publisher_id: str
    publisher_name: str
    rss_index_url: str | None = None
    feed_urls: tuple[str, ...] = ()
    default_timezone: str | None = None
    feed_path_prefixes: tuple[str, ...] = ()
    excluded_feed_urls: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ScraperSettings:
    """Hold runtime settings supplied through the process environment."""

    kafka_bootstrap_servers: str
    kafka_client_id: str
    kafka_delivery_timeout_seconds: float
    seeds_path: Path
    http_timeout_seconds: float
    workers: int
    limit_per_feed: int
    # Items published earlier than this many hours before the poll are not published; 0 keeps every item.
    max_age_hours: int = 168
    # JSON file remembering published articles across restarts; None remembers them only in this process.
    ledger_path: Path | None = None


def _positive_float(name: str, default: str) -> float:
    """Read a finite positive floating-point environment value."""

    raw = os.getenv(name, default)
    try:
        value = float(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be a number") from error
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _integer(name: str, default: str, minimum: int) -> int:
    """Read an integer environment value with an inclusive lower bound."""

    raw = os.getenv(name, default)
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def load_settings() -> ScraperSettings:
    """Load Twelve-Factor runtime configuration without reading a dotenv file."""

    bootstrap_servers = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
    client_id = os.getenv("KAFKA_CLIENT_ID", "news-scraper").strip()
    seeds_path = Path(os.getenv("NEWS_SEEDS_PATH", "/app/config/seeds.json"))
    ledger_path = os.getenv("NEWS_LEDGER_PATH", "/app/tmp/article-ledger.json").strip()
    if not bootstrap_servers or not client_id:
        raise ValueError("Kafka bootstrap servers and client ID must be nonempty")
    return ScraperSettings(
        kafka_bootstrap_servers=bootstrap_servers,
        kafka_client_id=client_id,
        kafka_delivery_timeout_seconds=_positive_float("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30"),
        seeds_path=seeds_path,
        http_timeout_seconds=_positive_float("NEWS_HTTP_TIMEOUT_SECONDS", "20"),
        workers=_integer("NEWS_WORKERS", "8", 1),
        limit_per_feed=_integer("NEWS_LIMIT_PER_FEED", "0", 0),
        max_age_hours=_integer("NEWS_MAX_AGE_HOURS", "168", 0),
        ledger_path=Path(ledger_path) if ledger_path else None,
    )


def _string(value: object, path: str, nullable: bool = False) -> str | None:
    """Return a nonempty string or reject a malformed seed field."""

    if value is None and nullable:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} must be a nonempty string")
    return value.strip()


def _string_tuple(value: object, path: str) -> tuple[str, ...]:
    """Return a tuple of nonempty strings from a seed array."""

    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{path} must be an array")
    result = tuple(_string(item, f"{path}[]") for item in value)
    return tuple(item for item in result if item is not None)


def _https_url(value: str, path: str) -> None:
    """Require an absolute HTTPS URL without embedded credentials."""

    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"{path} must be an absolute HTTPS URL without credentials")


def load_seeds(path: Path) -> dict[str, PublisherSeed]:
    """Load a closed JSON seed list and return publishers keyed by stable name."""

    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Cannot read News seed file: {path}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"News seed file is not valid JSON: {path}") from error
    if not isinstance(document, dict) or set(document) != {"publishers"} or not isinstance(document["publishers"], list):
        raise ValueError("News seed file must contain only a publishers array")

    allowed = {
        "name",
        "publisher_id",
        "publisher_name",
        "rss_index_url",
        "feed_urls",
        "default_timezone",
        "feed_path_prefixes",
        "excluded_feed_urls",
    }
    publishers: dict[str, PublisherSeed] = {}
    for index, raw in enumerate(document["publishers"]):
        path_prefix = f"publishers[{index}]"
        if not isinstance(raw, dict) or set(raw) - allowed:
            raise ValueError(f"{path_prefix} contains unsupported fields")
        name = _string(raw.get("name"), f"{path_prefix}.name")
        publisher_id = _string(raw.get("publisher_id"), f"{path_prefix}.publisher_id")
        publisher_name = _string(raw.get("publisher_name"), f"{path_prefix}.publisher_name")
        rss_index_url = _string(raw.get("rss_index_url"), f"{path_prefix}.rss_index_url", nullable=True)
        feed_urls = _string_tuple(raw.get("feed_urls"), f"{path_prefix}.feed_urls")
        default_timezone = _string(raw.get("default_timezone"), f"{path_prefix}.default_timezone", nullable=True)
        feed_path_prefixes = _string_tuple(raw.get("feed_path_prefixes"), f"{path_prefix}.feed_path_prefixes")
        excluded_feed_urls = _string_tuple(raw.get("excluded_feed_urls"), f"{path_prefix}.excluded_feed_urls")
        if rss_index_url is None and not feed_urls:
            raise ValueError(f"{path_prefix} requires rss_index_url or feed_urls")
        if rss_index_url is not None:
            _https_url(rss_index_url, f"{path_prefix}.rss_index_url")
        for feed_url in feed_urls:
            _https_url(feed_url, f"{path_prefix}.feed_urls[]")
        for excluded_url in excluded_feed_urls:
            _https_url(excluded_url, f"{path_prefix}.excluded_feed_urls[]")
        if default_timezone is not None:
            try:
                ZoneInfo(default_timezone)
            except ZoneInfoNotFoundError as error:
                raise ValueError(f"{path_prefix}.default_timezone is unknown") from error
        if any(not prefix.startswith("/") for prefix in feed_path_prefixes):
            raise ValueError(f"{path_prefix}.feed_path_prefixes must start with /")
        if name in publishers:
            raise ValueError(f"Duplicate News publisher seed: {name}")
        publishers[name] = PublisherSeed(
            name=name,
            publisher_id=publisher_id,
            publisher_name=publisher_name,
            rss_index_url=rss_index_url,
            feed_urls=feed_urls,
            default_timezone=default_timezone,
            feed_path_prefixes=feed_path_prefixes,
            excluded_feed_urls=excluded_feed_urls,
        )
    if not publishers:
        raise ValueError("News seed file must contain at least one publisher")
    return publishers
