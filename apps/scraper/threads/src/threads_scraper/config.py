"""Load environment settings and the verified Threads seed configuration."""

from __future__ import annotations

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
    """Hold runtime settings while keeping credentials out of repr."""

    username: str = field(repr=False)
    password: str = field(repr=False)
    session_dir: Path = Path("/app/session")
    seeds_path: Path = Path("/app/config/seeds.json")
    keywords_path: Path = Path("/app/config/keywords.json")
    search_sort: str = "recent"
    seed_limit: int = 100
    keyword_limit: int = 100
    max_age_hours: int = 168
    keyword_max_age_hours: int = 0
    feed_enabled: bool = False
    feed_limit: int = 300
    feed_max_age_hours: int = 48
    feed_timeout_seconds: float = 600
    feed_interval_minutes: float = 0
    relevance_window: int = 30
    download_images: bool = False
    seed_timeout_seconds: float = 180
    keyword_timeout_seconds: float = 300
    poll_timeout_seconds: float = 3600
    no_progress_checks: int = 20
    target_idle_seconds: float = 12
    scroll_wait_seconds: float = 1.5
    delay_seconds: float = 1
    browser_timeout_seconds: float = 30
    browser_restart_targets: int = 15
    login_timeout_seconds: float = 30
    headless: bool = True
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_client_id: str = "threads-scraper"
    kafka_delivery_timeout_seconds: float = 30


def normalize_username(value: str) -> str:
    """Return a normalized exact handle or raise ValueError for unsafe input."""

    normalized = value.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9._]{1,30}", normalized):
        raise ValueError("Threads username must be an exact handle")
    return normalized


def keyword_target(value: str) -> str:
    """Return a bounded keyword target ID or raise ValueError for an empty query."""

    query = " ".join(value.split())
    if not query or len(query) > 200:
        raise ValueError("Threads keyword must contain between 1 and 200 characters")
    return f"keyword:{query}"


def load_keywords(path: Path) -> dict[str, str]:
    """Load configured queries keyed by target ID; allow an empty JSON array."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Cannot load Threads keyword configuration") from None
    if not isinstance(raw, list) or any(not isinstance(value, str) for value in raw):
        raise ValueError("Threads keywords must be an array of strings")
    return {keyword_target(value): keyword_target(value).removeprefix("keyword:") for value in raw}


def _number(name: str, default: str, minimum: float, *, integer: bool = False) -> float | int:
    """Read a finite bounded number or raise ValueError naming only the setting."""

    try:
        value = int(os.getenv(name, default)) if integer else float(os.getenv(name, default))
    except ValueError:
        raise ValueError(f"{name} must be a valid number") from None
    if not math.isfinite(value) or value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def load_settings() -> ScraperSettings:
    """Read process environment without opening dotenv files or exposing secrets."""

    raw_username = os.getenv("THREADS_USERNAME", "").strip()
    username = normalize_username(raw_username) if raw_username else ""
    password = os.getenv("THREADS_PASSWORD", "")
    headless = os.getenv("THREADS_HEADLESS", "true").strip().lower()
    if headless not in {"true", "false"}:
        raise ValueError("THREADS_HEADLESS must be true or false")
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
    client_id = os.getenv("KAFKA_CLIENT_ID", "threads-scraper").strip()
    if not bootstrap or not client_id:
        raise ValueError("Kafka bootstrap servers and client ID must be nonempty")
    search_sort = os.getenv("THREADS_SEARCH_SORT", "recent").strip().lower()
    if search_sort not in {"recent", "top"}:
        raise ValueError("THREADS_SEARCH_SORT must be recent or top")
    feed_enabled = os.getenv("THREADS_FEED_ENABLED", "false").strip().lower()
    if feed_enabled not in {"true", "false"}:
        raise ValueError("THREADS_FEED_ENABLED must be true or false")
    return ScraperSettings(
        **collection_defaults(Source.THREADS),
        username=username,
        password=password,
        session_dir=Path(os.getenv("THREADS_SESSION_DIR", "/app/session")),
        seeds_path=Path(os.getenv("THREADS_SEEDS_PATH", "/app/config/seeds.json")),
        keywords_path=Path(os.getenv("THREADS_KEYWORDS_PATH", "/app/config/keywords.json")),
        search_sort=search_sort,
        seed_limit=int(_number("THREADS_SEED_LIMIT", "100", 1, integer=True)),
        keyword_limit=int(_number("THREADS_KEYWORD_LIMIT", "100", 1, integer=True)),
        max_age_hours=int(_number("THREADS_MAX_AGE_HOURS", "168", 0, integer=True)),
        keyword_max_age_hours=int(_number("THREADS_KEYWORD_MAX_AGE_HOURS", "168", 0, integer=True)),
        feed_enabled=feed_enabled == "true",
        feed_limit=int(_number("THREADS_FEED_LIMIT", "300", 1, integer=True)),
        feed_max_age_hours=int(_number("THREADS_FEED_MAX_AGE_HOURS", "48", 0, integer=True)),
        feed_timeout_seconds=float(_number("THREADS_FEED_TIMEOUT_SECONDS", "600", 0.1)),
        feed_interval_minutes=float(_number("THREADS_FEED_INTERVAL_MINUTES", "0", 0)),
        relevance_window=int(_number("THREADS_RELEVANCE_WINDOW", "30", 0, integer=True)),
        seed_timeout_seconds=float(_number("THREADS_SEED_TIMEOUT_SECONDS", "180", 0.1)),
        keyword_timeout_seconds=float(_number("THREADS_KEYWORD_TIMEOUT_SECONDS", "300", 0.1)),
        poll_timeout_seconds=float(_number("THREADS_POLL_TIMEOUT_SECONDS", "3600", 0.1)),
        no_progress_checks=int(_number("THREADS_NO_PROGRESS_CHECKS", "20", 1, integer=True)),
        target_idle_seconds=float(_number("THREADS_TARGET_IDLE_SECONDS", "12", 0.1)),
        scroll_wait_seconds=float(_number("THREADS_SCROLL_WAIT_SECONDS", "1.5", 0.01)),
        delay_seconds=float(_number("THREADS_DELAY_SECONDS", "1", 0)),
        browser_timeout_seconds=float(_number("THREADS_BROWSER_TIMEOUT_SECONDS", "30", 0.1)),
        browser_restart_targets=int(_number("THREADS_BROWSER_RESTART_TARGETS", "15", 0, integer=True)),
        login_timeout_seconds=float(_number("THREADS_LOGIN_TIMEOUT_SECONDS", "30", 0.1)),
        headless=headless == "true",
        kafka_bootstrap_servers=bootstrap,
        kafka_client_id=client_id,
        kafka_delivery_timeout_seconds=float(_number("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30", 0.1)),
    )


def load_seeds(path: Path) -> dict[str, str]:
    """Load exact profile names from JSON and return a deduplicated target map."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Cannot load Threads seed configuration") from None
    if not isinstance(raw, list) or not raw or any(not isinstance(value, str) for value in raw):
        raise ValueError("Threads seeds must be a nonempty array of usernames")
    names = [normalize_username(value) for value in raw]
    return {name: name for name in names}
