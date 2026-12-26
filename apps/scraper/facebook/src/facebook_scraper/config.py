"""Load Facebook environment budgets and exact Page/query configuration."""

import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from scraper_shared.api.enrichment import collection_defaults
from trend_contracts import Source

BROWSER_CHANNELS = ("", "chrome")
SEARCH_FRESHNESS = ("d", "w", "m", "")
SearchFreshness = Literal["d", "w", "m", ""]
# logged_out: never signed in (ADR-0025). session: the persistent profile holds an account an operator
# signed into once with --login (ADR-0028); the scraper never types credentials.
AUTH_MODES = ("logged_out", "session")
AuthMode = Literal["logged_out", "session"]
# auto: Facebook search when signed in, DuckDuckGo otherwise.
KEYWORD_SEARCHES = ("auto", "facebook", "duckduckgo")
KeywordSearch = Literal["auto", "facebook", "duckduckgo"]


@dataclass(frozen=True, slots=True)
class ScraperSettings:
    """Hold collection limits, pacing ranges and browser settings; no credential exists by design."""

    session_dir: Path = Path("/app/session")
    seeds_path: Path = Path("/app/config/seeds.json")
    keywords_path: Path = Path("/app/config/keywords.json")
    seed_limit: int = 30
    keyword_limit: int = 20
    max_age_hours: int = 168
    download_images: bool = False
    seed_timeout_seconds: float = 180
    keyword_timeout_seconds: float = 600
    poll_timeout_seconds: float = 3600
    browser_timeout_seconds: float = 30
    initial_wait_min_seconds: float = 2
    initial_wait_max_seconds: float = 3
    scroll_wait_min_seconds: float = 1
    scroll_wait_max_seconds: float = 2
    scroll_delta_min: int = 900
    scroll_delta_max: int = 1500
    max_scrolls: int = 60
    no_progress_checks: int = 3
    target_delay_min_seconds: float = 2
    target_delay_max_seconds: float = 5
    keyword_delay_min_seconds: float = 8
    keyword_delay_max_seconds: float = 15
    batch_cooldown_every: int = 20
    batch_cooldown_min_seconds: float = 45
    batch_cooldown_max_seconds: float = 90
    interleave_keywords: bool = True
    permalink_delay_min_seconds: float = 1.5
    permalink_delay_max_seconds: float = 3
    refresh_per_day: int = 50
    refresh_per_poll: int = 5
    auth_mode: AuthMode = "logged_out"
    keyword_search: KeywordSearch = "auto"
    login_timeout_seconds: float = 900
    search_freshness: SearchFreshness = "d"
    search_pages: int = 2
    search_region: str = "vn-vi"
    headless: bool = False
    disable_gpu: bool = False
    block_media: bool = True
    browser_channel: str = "chrome"
    timezone_id: str = "Asia/Ho_Chi_Minh"
    author_hash_salt: str = "socitrend-facebook"
    report_root: Path = Path("/app/tmp")
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_client_id: str = "facebook-scraper"
    kafka_delivery_timeout_seconds: float = 30


def normalize_page(value: str) -> str:
    """Return an exact lowercase Page vanity name, numeric Page ID or public Group path.

    @param value: Raw seed text, optionally prefixed with ``@``.
    @returns: The normalized identity used in ``https://www.facebook.com/<identity>`` (a Group is ``groups/<id>``).
    @raises ValueError: When the text is neither a plain Page name nor ``groups/<id>`` (no URL or query).
    """

    normalized = value.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9.]{2,100}|groups/[a-z0-9._-]{2,100}", normalized):
        raise ValueError("Facebook seed must be an exact Page name or groups/<group ID>")
    return normalized


def keyword_target(value: str) -> str:
    """Return a stable query ID or reject an empty or oversized search phrase.

    @param value: Raw search phrase.
    @returns: ``keyword:<collapsed phrase>``.
    @raises ValueError: When the phrase is empty or longer than 200 characters.
    """

    query = " ".join(value.split())
    if not query or len(query) > 200:
        raise ValueError("Facebook keyword must contain between 1 and 200 characters")
    return f"keyword:{query}"


def _array(path: Path) -> list[str]:
    """Read a string array or raise a safe configuration error without its contents."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Cannot load Facebook target configuration") from None
    if not isinstance(raw, list) or any(not isinstance(value, str) for value in raw):
        raise ValueError("Facebook target configuration must be a string array")
    return raw


def load_seeds(path: Path) -> dict[str, str]:
    """Load nonempty exact Page names, deduplicated by normalized identity.

    @param path: JSON file holding a string array.
    @returns: Mapping of normalized Page name to itself (the CLI has no display names).
    @raises ValueError: When the file is unreadable, empty or holds an invalid Page name.
    """

    values = _array(path)
    if not values:
        raise ValueError("Facebook seeds must be nonempty")
    return {normalize_page(value): normalize_page(value) for value in values}


def load_keywords(path: Path) -> dict[str, str]:
    """Load configured queries; an empty array disables automatic query collection.

    @param path: JSON file holding a string array.
    @returns: Mapping of ``keyword:<query>`` target ID to the query.
    @raises ValueError: When the file is unreadable or holds an invalid query.
    """

    return {keyword_target(value): keyword_target(value).removeprefix("keyword:") for value in _array(path)}


def _number(name: str, default: str, minimum: float, *, integer: bool = False) -> float | int:
    """Return a finite bounded number or raise ValueError naming only its setting."""

    try:
        value = int(os.getenv(name, default)) if integer else float(os.getenv(name, default))
        valid = math.isfinite(value) and value >= minimum
    except (ValueError, OverflowError):
        raise ValueError(f"{name} must be a finite number") from None
    if not valid:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _boolean(name: str, default: bool) -> bool:
    """Read a strict environment boolean or raise ValueError naming only its key."""

    value = os.getenv(name, str(default)).strip().lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


_NUMERIC = (
    ("seed_limit", "30", 1, True), ("keyword_limit", "20", 1, True), ("max_age_hours", "168", 0, True),
    ("seed_timeout_seconds", "180", 0.1, False), ("keyword_timeout_seconds", "600", 0.1, False),
    ("poll_timeout_seconds", "3600", 0.1, False), ("browser_timeout_seconds", "30", 0.1, False),
    ("initial_wait_min_seconds", "2", 0, False), ("initial_wait_max_seconds", "3", 0, False),
    ("scroll_wait_min_seconds", "1", 0.01, False), ("scroll_wait_max_seconds", "2", 0.01, False),
    ("scroll_delta_min", "900", 1, True), ("scroll_delta_max", "1500", 1, True),
    ("max_scrolls", "60", 0, True), ("no_progress_checks", "3", 1, True),
    ("target_delay_min_seconds", "2", 0, False), ("target_delay_max_seconds", "5", 0, False),
    ("keyword_delay_min_seconds", "8", 0, False), ("keyword_delay_max_seconds", "15", 0, False),
    ("batch_cooldown_every", "20", 0, True),
    ("batch_cooldown_min_seconds", "45", 0, False), ("batch_cooldown_max_seconds", "90", 0, False),
    ("permalink_delay_min_seconds", "1.5", 0, False), ("permalink_delay_max_seconds", "3", 0, False),
    ("refresh_per_day", "50", 0, True), ("refresh_per_poll", "5", 0, True),
    ("search_pages", "2", 1, True), ("login_timeout_seconds", "900", 1, False),
)
_RANGES = (
    ("initial_wait_min_seconds", "initial_wait_max_seconds"),
    ("scroll_wait_min_seconds", "scroll_wait_max_seconds"),
    ("scroll_delta_min", "scroll_delta_max"),
    ("target_delay_min_seconds", "target_delay_max_seconds"),
    ("keyword_delay_min_seconds", "keyword_delay_max_seconds"),
    ("batch_cooldown_min_seconds", "batch_cooldown_max_seconds"),
    ("permalink_delay_min_seconds", "permalink_delay_max_seconds"),
)


def load_settings() -> ScraperSettings:
    """Read process environment only and reject unusable configuration before crawling.

    @returns: Validated immutable settings.
    @raises ValueError: Naming only the offending variable, never its value.
    """

    browser_channel = os.getenv("FACEBOOK_BROWSER_CHANNEL", "chrome").strip().lower()
    if browser_channel not in BROWSER_CHANNELS:
        raise ValueError("FACEBOOK_BROWSER_CHANNEL must be empty (bundled Chromium) or chrome")
    timezone_id = os.getenv("FACEBOOK_TIMEZONE_ID", "Asia/Ho_Chi_Minh").strip()
    # An IANA name only; Chrome rejects unknown zones at launch, this guards against free text.
    if not re.fullmatch(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}", timezone_id):
        raise ValueError("FACEBOOK_TIMEZONE_ID must be an IANA time zone name")
    auth_mode = os.getenv("FACEBOOK_AUTH_MODE", "logged_out").strip().lower()
    if auth_mode not in AUTH_MODES:
        raise ValueError("FACEBOOK_AUTH_MODE must be logged_out or session")
    keyword_search = os.getenv("FACEBOOK_KEYWORD_SEARCH", "auto").strip().lower()
    if keyword_search not in KEYWORD_SEARCHES:
        raise ValueError("FACEBOOK_KEYWORD_SEARCH must be auto, facebook or duckduckgo")
    if keyword_search == "facebook" and auth_mode != "session":
        raise ValueError("FACEBOOK_KEYWORD_SEARCH=facebook requires FACEBOOK_AUTH_MODE=session")
    freshness = os.getenv("FACEBOOK_SEARCH_FRESHNESS", "d").strip().lower()
    if freshness not in SEARCH_FRESHNESS:
        raise ValueError("FACEBOOK_SEARCH_FRESHNESS must be d, w, m or empty")
    region = os.getenv("FACEBOOK_SEARCH_REGION", "vn-vi").strip().lower()
    if not re.fullmatch(r"(?:[a-z]{2}-[a-z]{2}|wt-wt)?", region):
        raise ValueError("FACEBOOK_SEARCH_REGION must be a DuckDuckGo region such as vn-vi")
    salt = os.getenv("FACEBOOK_AUTHOR_HASH_SALT", "socitrend-facebook").strip()
    if not salt:
        raise ValueError("FACEBOOK_AUTHOR_HASH_SALT must be nonempty")
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
    client_id = os.getenv("KAFKA_CLIENT_ID", "facebook-scraper").strip()
    if not bootstrap or not client_id:
        raise ValueError("Kafka bootstrap servers and client ID must be nonempty")
    numeric = {name: _number(f"FACEBOOK_{name.upper()}", default, minimum, integer=integer)
               for name, default, minimum, integer in _NUMERIC}
    for minimum_name, maximum_name in _RANGES:
        if numeric[minimum_name] > numeric[maximum_name]:
            raise ValueError(f"FACEBOOK_{minimum_name.upper()} must not exceed FACEBOOK_{maximum_name.upper()}")
    return ScraperSettings(
        **collection_defaults(Source.FACEBOOK),
        session_dir=Path(os.getenv("FACEBOOK_SESSION_DIR", "/app/session")),
        seeds_path=Path(os.getenv("FACEBOOK_SEEDS_PATH", "/app/config/seeds.json")),
        keywords_path=Path(os.getenv("FACEBOOK_KEYWORDS_PATH", "/app/config/keywords.json")),
        headless=_boolean("FACEBOOK_HEADLESS", False),
        disable_gpu=_boolean("FACEBOOK_DISABLE_GPU", False),
        block_media=_boolean("FACEBOOK_BLOCK_MEDIA", True),
        interleave_keywords=_boolean("FACEBOOK_INTERLEAVE_KEYWORDS", True),
        browser_channel=browser_channel, timezone_id=timezone_id,
        auth_mode=auth_mode, keyword_search=keyword_search,
        search_freshness=freshness, search_region=region, author_hash_salt=salt,
        report_root=Path(os.getenv("FACEBOOK_REPORT_ROOT", "/app/tmp")),
        kafka_bootstrap_servers=bootstrap, kafka_client_id=client_id,
        kafka_delivery_timeout_seconds=float(_number("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30", 0.1)),
        **numeric,
    )
