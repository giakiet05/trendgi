"""Load TikTok environment budgets and exact seed/query configuration."""

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from scraper_shared.api.enrichment import collection_defaults
from trend_contracts import Source

from tiktok_scraper.engine import BROWSER_ENGINES, BrowserEngine

BROWSER_CHANNELS = ("", "chrome")
CAPTCHA_SOLVERS = ("none", "local", "sadcaptcha", "eulerstream")
# Each provider speaks its own protocol; TIKTOK_CAPTCHA_API_URL only overrides the host it is served on.
DEFAULT_CAPTCHA_API_URLS = {"sadcaptcha": "https://www.sadcaptcha.com/api/v1", "eulerstream": "https://tiktok.eulerstream.com"}


@dataclass(frozen=True, slots=True)
class ScraperSettings:
    """Hold independent limits and browser settings without loading secret files."""

    session_dir: Path = Path("/app/session")
    seeds_path: Path = Path("/app/config/seeds.json")
    keywords_path: Path = Path("/app/config/keywords.json")
    seed_limit: int = 100
    keyword_limit: int = 100
    max_age_hours: int = 168
    download_images: bool = False
    fetch_transcript: bool = True
    keyword_search_surface: Literal["top", "video"] = "top"
    seed_timeout_seconds: float = 180
    keyword_timeout_seconds: float = 300
    poll_timeout_seconds: float = 3600
    browser_timeout_seconds: float = 30
    initial_wait_min_seconds: float = 1.5
    initial_wait_max_seconds: float = 3
    scroll_wait_min_seconds: float = 1
    scroll_wait_max_seconds: float = 2
    target_delay_min_seconds: float = 3
    target_delay_max_seconds: float = 8
    scroll_delta_min: int = 700
    scroll_delta_max: int = 1400
    no_progress_checks: int = 6
    max_scrolls: int = 200
    challenge_wait_seconds: float = 0
    session_setup_timeout_seconds: float = 300
    headless: bool = True
    disable_gpu: bool = False
    browser_engine: BrowserEngine = "patchright"
    browser_channel: str = "chrome"
    timezone_id: str = "Asia/Ho_Chi_Minh"
    captcha_solver: Literal["none", "local", "sadcaptcha", "eulerstream"] = "local"
    captcha_api_url: str = ""
    captcha_api_key: str = field(default="", repr=False)
    captcha_max_attempts: int = 3
    captcha_reload_rounds: int = 1
    captcha_api_timeout_seconds: float = 20
    pacing_enabled: bool = False
    pause_min_seconds: float = 30
    pause_max_seconds: float = 60
    pacing_scroll_wait_min_seconds: float = 3
    pacing_scroll_wait_max_seconds: float = 6
    batch_target_count: int = 5
    batch_active_seconds: float = 900
    batch_pause_min_seconds: float = 180
    batch_pause_max_seconds: float = 300
    recycle_tabs: bool = True
    browsing_enabled: bool = False
    browsing_action_min: int = 1
    browsing_action_max: int = 2
    browsing_scroll_min: int = 1
    browsing_scroll_max: int = 3
    browsing_wait_min_seconds: float = 3
    browsing_wait_max_seconds: float = 8
    browsing_budget_seconds: float = 45
    challenge_pause_min_seconds: float = 20
    challenge_pause_max_seconds: float = 40
    recovery_pause_min_seconds: float = 300
    recovery_pause_max_seconds: float = 600
    rate_limit_pause_seconds: float = 120
    rate_limit_max_pauses: int = 3
    empty_target_threshold: int = 3
    empty_confirm_seconds: float = 1
    report_root: Path = Path("/app/tmp")
    kafka_bootstrap_servers: str = "kafka:9092"
    kafka_client_id: str = "tiktok-scraper"
    kafka_delivery_timeout_seconds: float = 30


def normalize_username(value: str) -> str:
    """Return an exact normalized TikTok handle or reject unsafe/invalid input."""

    normalized = value.strip().removeprefix("@").lower()
    if not re.fullmatch(r"[a-z0-9._]{2,24}", normalized):
        raise ValueError("TikTok username must be an exact handle")
    return normalized


def keyword_target(value: str) -> str:
    """Return a stable query ID or reject an empty or oversized search phrase."""

    query = " ".join(value.split())
    if not query or len(query) > 200:
        raise ValueError("TikTok keyword must contain between 1 and 200 characters")
    return f"keyword:{query}"


def _array(path: Path) -> list[str]:
    """Read a string array or raise a safe configuration error without its contents."""

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Cannot load TikTok target configuration") from None
    if not isinstance(raw, list) or any(not isinstance(value, str) for value in raw):
        raise ValueError("TikTok target configuration must be a string array")
    return raw


def load_seeds(path: Path) -> dict[str, str]:
    """Load nonempty exact handles, deduplicated by normalized username."""

    values = _array(path)
    if not values:
        raise ValueError("TikTok seeds must be nonempty")
    return {normalize_username(value): normalize_username(value) for value in values}


def load_keywords(path: Path) -> dict[str, str]:
    """Load configured queries; an empty array disables automatic query collection."""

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


def _ordered_range(values: dict[str, float | int], minimum_name: str, maximum_name: str) -> None:
    """Reject a pacing range whose lower bound exceeds its upper bound."""

    if values[minimum_name] > values[maximum_name]:
        raise ValueError(f"TIKTOK_{minimum_name.upper()} must not exceed TIKTOK_{maximum_name.upper()}")


def _boolean(name: str, default: bool) -> bool:
    """Read a strict environment boolean or raise ValueError naming only its key."""

    value = os.getenv(name, str(default)).strip().lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return value == "true"


def load_settings() -> ScraperSettings:
    """Read process environment only and reject unusable configuration before crawling."""

    headless = os.getenv("TIKTOK_HEADLESS", "true").strip().lower()
    if headless not in {"true", "false"}:
        raise ValueError("TIKTOK_HEADLESS must be true or false")
    disable_gpu = os.getenv("TIKTOK_DISABLE_GPU", "false").strip().lower()
    if disable_gpu not in {"true", "false"}:
        raise ValueError("TIKTOK_DISABLE_GPU must be true or false")
    browser_engine = os.getenv("TIKTOK_BROWSER_ENGINE", "patchright").strip().lower()
    if browser_engine not in BROWSER_ENGINES:
        raise ValueError("TIKTOK_BROWSER_ENGINE must be playwright or patchright")
    browser_channel = os.getenv("TIKTOK_BROWSER_CHANNEL", "chrome").strip().lower()
    if browser_channel not in BROWSER_CHANNELS:
        raise ValueError("TIKTOK_BROWSER_CHANNEL must be empty (bundled Chromium) or chrome")
    timezone_id = os.getenv("TIKTOK_TIMEZONE_ID", "Asia/Ho_Chi_Minh").strip()
    # An IANA name only; Chromium rejects unknown zones at launch, this guards against free text.
    if not re.fullmatch(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}", timezone_id):
        raise ValueError("TIKTOK_TIMEZONE_ID must be an IANA time zone name")
    captcha_solver = os.getenv("TIKTOK_CAPTCHA_SOLVER", "local").strip().lower()
    if captcha_solver not in CAPTCHA_SOLVERS:
        raise ValueError("TIKTOK_CAPTCHA_SOLVER must be none, local, sadcaptcha or eulerstream")
    captcha_api_url = os.getenv("TIKTOK_CAPTCHA_API_URL", "").strip() or DEFAULT_CAPTCHA_API_URLS.get(captcha_solver, "")
    captcha_api_key = os.getenv("TIKTOK_CAPTCHA_API_KEY", "").strip()
    if captcha_solver not in ("none", "local"):
        if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::\d+)?(?:/[A-Za-z0-9._~/-]*)?", captcha_api_url):
            raise ValueError("TIKTOK_CAPTCHA_API_URL must be an https URL without query or credentials")
        if not captcha_api_key:
            raise ValueError("TIKTOK_CAPTCHA_SOLVER requires TIKTOK_CAPTCHA_API_KEY")
    bootstrap = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092").strip()
    search_surface = os.getenv("TIKTOK_KEYWORD_SEARCH_SURFACE", "top").strip().lower()
    if search_surface not in {"top", "video"}:
        raise ValueError("TIKTOK_KEYWORD_SEARCH_SURFACE must be top or video")
    client_id = os.getenv("KAFKA_CLIENT_ID", "tiktok-scraper").strip()
    if not bootstrap or not client_id:
        raise ValueError("Kafka bootstrap servers and client ID must be nonempty")
    numeric = {}
    for name, default, minimum, integer in (
        ("seed_limit", "100", 1, True), ("keyword_limit", "100", 1, True), ("max_age_hours", "168", 0, True),
        ("seed_timeout_seconds", "180", 0.1, False), ("keyword_timeout_seconds", "300", 0.1, False),
        ("poll_timeout_seconds", "3600", 0.1, False), ("browser_timeout_seconds", "30", 0.1, False),
        ("initial_wait_min_seconds", "1.5", 0, False), ("initial_wait_max_seconds", "3", 0, False),
        ("scroll_wait_min_seconds", "1", 0.01, False), ("scroll_wait_max_seconds", "2", 0.01, False),
        ("target_delay_min_seconds", "3", 0, False), ("target_delay_max_seconds", "8", 0, False),
        ("scroll_delta_min", "700", 1, True), ("scroll_delta_max", "1400", 1, True),
        ("no_progress_checks", "6", 1, True), ("max_scrolls", "200", 0, True),
        ("challenge_wait_seconds", "0", 0, False), ("session_setup_timeout_seconds", "300", 0.1, False),
        ("pause_min_seconds", "30", 0, False), ("pause_max_seconds", "60", 0, False),
        ("pacing_scroll_wait_min_seconds", "3", 0.01, False), ("pacing_scroll_wait_max_seconds", "6", 0.01, False),
        ("batch_target_count", "5", 1, True), ("batch_active_seconds", "900", 0.1, False),
        ("batch_pause_min_seconds", "180", 0, False), ("batch_pause_max_seconds", "300", 0, False),
        ("browsing_action_min", "1", 1, True), ("browsing_action_max", "2", 1, True),
        ("browsing_scroll_min", "1", 0, True), ("browsing_scroll_max", "3", 0, True),
        ("browsing_wait_min_seconds", "3", 0, False), ("browsing_wait_max_seconds", "8", 0, False),
        ("browsing_budget_seconds", "45", 0.1, False),
        ("challenge_pause_min_seconds", "20", 0, False), ("challenge_pause_max_seconds", "40", 0, False),
        ("recovery_pause_min_seconds", "300", 0, False), ("recovery_pause_max_seconds", "600", 0, False),
        ("rate_limit_pause_seconds", "120", 0, False), ("rate_limit_max_pauses", "3", 0, True),
        ("empty_target_threshold", "3", 1, True), ("empty_confirm_seconds", "1", 0.1, False),
        ("captcha_max_attempts", "3", 1, True), ("captcha_reload_rounds", "1", 0, True), ("captcha_api_timeout_seconds", "20", 0.1, False),
    ):
        numeric[name] = _number(f"TIKTOK_{name.upper()}", default, minimum, integer=integer)
    for minimum_name, maximum_name in (
        ("initial_wait_min_seconds", "initial_wait_max_seconds"),
        ("scroll_wait_min_seconds", "scroll_wait_max_seconds"),
        ("target_delay_min_seconds", "target_delay_max_seconds"),
        ("scroll_delta_min", "scroll_delta_max"),
        ("pause_min_seconds", "pause_max_seconds"),
        ("pacing_scroll_wait_min_seconds", "pacing_scroll_wait_max_seconds"),
        ("batch_pause_min_seconds", "batch_pause_max_seconds"),
        ("browsing_action_min", "browsing_action_max"),
        ("browsing_scroll_min", "browsing_scroll_max"),
        ("browsing_wait_min_seconds", "browsing_wait_max_seconds"),
        ("challenge_pause_min_seconds", "challenge_pause_max_seconds"),
        ("recovery_pause_min_seconds", "recovery_pause_max_seconds"),
    ):
        _ordered_range(numeric, minimum_name, maximum_name)
    return ScraperSettings(
        **collection_defaults(Source.TIKTOK),
        session_dir=Path(os.getenv("TIKTOK_SESSION_DIR", "/app/session")),
        seeds_path=Path(os.getenv("TIKTOK_SEEDS_PATH", "/app/config/seeds.json")),
        keywords_path=Path(os.getenv("TIKTOK_KEYWORDS_PATH", "/app/config/keywords.json")),
        keyword_search_surface=search_surface,
        headless=headless == "true", disable_gpu=disable_gpu == "true", **numeric,
        browser_engine=browser_engine, browser_channel=browser_channel, timezone_id=timezone_id,
        captcha_solver=captcha_solver, captcha_api_url=captcha_api_url, captcha_api_key=captcha_api_key,
        pacing_enabled=_boolean("TIKTOK_PACING_ENABLED", False),
        recycle_tabs=_boolean("TIKTOK_RECYCLE_TABS", True),
        browsing_enabled=_boolean("TIKTOK_BROWSING_ENABLED", False),
        report_root=Path(os.getenv("TIKTOK_REPORT_ROOT", "/app/tmp")),
        kafka_bootstrap_servers=bootstrap, kafka_client_id=client_id,
        kafka_delivery_timeout_seconds=float(_number("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30", 0.1)),
    )
