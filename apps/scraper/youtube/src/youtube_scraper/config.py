"""Load independent YouTube budgets and experiment-compatible seed configuration."""

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from scraper_shared.api.enrichment import collection_defaults
from trend_contracts import Source


@dataclass(frozen=True, slots=True)
class ScraperSettings:
    """Keep API credentials private and hold environment-controlled collection budgets."""

    api_key: str = field(default="", repr=False)
    seeds_path: Path = Path("/app/config/seeds.json")
    keywords_path: Path = Path("/app/config/keywords.json")
    seed_limit: int = 100
    keyword_limit: int = 100
    max_age_hours: int = 168
    download_images: bool = False
    fetch_transcript: bool = True
    fetch_comments: bool = False
    comments_per_target: int = 10
    comments_per_post: int = 20
    comment_author_salt: str = field(default="trend-comments-v1", repr=False)
    seed_timeout_seconds: float = 180
    keyword_timeout_seconds: float = 300
    poll_timeout_seconds: float = 3600
    request_timeout_seconds: float = 30
    delay_seconds: float = 0
    # Channels collected at the same time; the API quota is per request, so this only changes wall time.
    workers: int = 4
    search_order: str = "date"
    search_region: str = "VN"
    search_language: str = "vi"
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_client_id: str = "youtube-scraper"
    kafka_delivery_timeout_seconds: float = 30


def _number(name: str, default: str, minimum: float, *, integer: bool = False) -> float | int:
    """Return a validated numeric setting or raise ValueError without exposing its value."""

    try:
        value = int(os.getenv(name, default)) if integer else float(os.getenv(name, default))
        valid = math.isfinite(value) and value >= minimum
    except (ValueError, OverflowError):
        raise ValueError(f"{name} must be a finite number") from None
    if not valid:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def load_settings() -> ScraperSettings:
    """Read process environment only; reject invalid budgets before any API request."""

    orders = {"date": "date", "relevance": "relevance", "viewcount": "viewCount", "rating": "rating"}
    order = orders.get(os.getenv("YOUTUBE_SEARCH_ORDER", "date").strip().lower())
    if order is None:
        raise ValueError("YOUTUBE_SEARCH_ORDER must be date, relevance, viewCount, or rating")
    region = os.getenv("YOUTUBE_SEARCH_REGION", "VN").strip().upper()
    language = os.getenv("YOUTUBE_SEARCH_LANGUAGE", "vi").strip()
    if region and not re.fullmatch(r"[A-Z]{2}", region):
        raise ValueError("YOUTUBE_SEARCH_REGION must be empty or a two-letter country code")
    if language and not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z]{2,8})?", language):
        raise ValueError("YOUTUBE_SEARCH_LANGUAGE must be empty or a language code")
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
    client_id = os.getenv("KAFKA_CLIENT_ID", "youtube-scraper").strip()
    if not bootstrap or not client_id:
        raise ValueError("Kafka bootstrap servers and client ID must be nonempty")
    return ScraperSettings(
        **collection_defaults(Source.YOUTUBE),
        api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
        seeds_path=Path(os.getenv("YOUTUBE_SEEDS_PATH", "/app/config/seeds.json")),
        keywords_path=Path(os.getenv("YOUTUBE_KEYWORDS_PATH", "/app/config/keywords.json")),
        seed_limit=int(_number("YOUTUBE_SEED_LIMIT", "100", 1, integer=True)),
        keyword_limit=int(_number("YOUTUBE_KEYWORD_LIMIT", "100", 1, integer=True)),
        max_age_hours=int(_number("YOUTUBE_MAX_AGE_HOURS", "168", 0, integer=True)),
        comments_per_target=int(_number("YOUTUBE_COMMENTS_PER_TARGET", "10", 1, integer=True)),
        comments_per_post=int(_number("YOUTUBE_COMMENTS_PER_POST", "20", 1, integer=True)),
        comment_author_salt=os.getenv("COMMENT_AUTHOR_SALT", "trend-comments-v1").strip() or "trend-comments-v1",
        seed_timeout_seconds=float(_number("YOUTUBE_SEED_TIMEOUT_SECONDS", "180", 0.1)),
        keyword_timeout_seconds=float(_number("YOUTUBE_KEYWORD_TIMEOUT_SECONDS", "300", 0.1)),
        poll_timeout_seconds=float(_number("YOUTUBE_POLL_TIMEOUT_SECONDS", "3600", 0.1)),
        request_timeout_seconds=float(_number("YOUTUBE_REQUEST_TIMEOUT_SECONDS", "30", 0.1)),
        delay_seconds=float(_number("YOUTUBE_DELAY_SECONDS", "0", 0)),
        workers=int(_number("YOUTUBE_WORKERS", "4", 1, integer=True)),
        search_order=order, search_region=region, search_language=language,
        kafka_bootstrap_servers=bootstrap, kafka_client_id=client_id,
        kafka_delivery_timeout_seconds=float(_number("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30", 0.1)),
    )


def _load_array(path: Path) -> list:
    """Load a JSON array or raise a configuration-only error without file contents."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Cannot load YouTube target configuration") from None
    if not isinstance(raw, list):
        raise ValueError("YouTube target configuration must be an array")
    return raw


def load_seeds(path: Path) -> dict[str, dict[str, str]]:
    """Validate experiment-style seed objects and index them by exact channel ID."""

    seeds = {}
    for raw in _load_array(path):
        if not isinstance(raw, dict) or not isinstance(raw.get("channel_id"), str):
            raise ValueError("YouTube seed must contain a channel_id")
        channel_id = raw["channel_id"]
        if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
            raise ValueError("YouTube channel_id must be an exact UC channel ID")
        if any(not isinstance(raw.get(name, ""), str) for name in ("name", "group")):
            raise ValueError("YouTube seed name and group must be strings")
        seeds[channel_id] = {"channel_id": channel_id, "name": raw.get("name", ""), "group": raw.get("group", "")}
    if not seeds:
        raise ValueError("YouTube seeds must be nonempty")
    return seeds


def keyword_target(value: str) -> str:
    """Return a normalized configured/ad-hoc query ID or reject empty/oversized input."""

    query = " ".join(value.split())
    if not query or len(query) > 200:
        raise ValueError("YouTube keyword must contain between 1 and 200 characters")
    return f"keyword:{query}"


def load_keywords(path: Path) -> dict[str, str]:
    """Load optional keyword targets without inventing queries when the array is empty."""

    raw = _load_array(path)
    if any(not isinstance(value, str) for value in raw):
        raise ValueError("YouTube keywords must be an array of strings")
    return {keyword_target(value): keyword_target(value).removeprefix("keyword:") for value in raw}
