"""Load deployment-varying subtitle configuration once from process environment."""

import ipaddress
import math
import os
import re
from dataclasses import dataclass, fields

# Upper bound on concurrent transcript fetches; more mostly invites rate limiting and challenges.
MAX_WORKERS = 16

def environment_settings[T](settings_type: type[T], prefix: str) -> T:
    """Build typed dataclass settings from prefixed env vars; errors expose names only."""

    defaults = settings_type()
    values = {}
    for item in fields(defaults):
        # Non-init fields hold runtime state (for example caches), never deployment configuration.
        if not item.init:
            continue
        name = prefix + item.name.upper()
        default = getattr(defaults, item.name)
        raw = os.getenv(name)
        if raw is None:
            values[item.name] = default
            continue
        raw = raw.strip()
        try:
            if type(default) is bool:
                if raw.lower() not in {"true", "false"}:
                    raise ValueError()
                value = raw.lower() == "true"
            elif type(default) is int:
                value = int(raw)
            elif type(default) is float:
                value = float(raw)
            elif isinstance(default, tuple):
                value = tuple(part.strip().lower() for part in raw.split(","))
            else:
                value = raw
        except (ValueError, OverflowError):
            raise ValueError(f"{name} has an invalid value type") from None
        values[item.name] = value
    try:
        return settings_type(**values)
    except ValueError as error:
        raise ValueError(f"{prefix}{error}") from None


def valid_domain(value: str) -> bool:
    """Accept explicit DNS host/domain names, excluding IPs, wildcards and URL syntax."""

    try:
        ipaddress.ip_address(value)
        return False
    except ValueError:
        return len(value) <= 253 and "." in value and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in value.split(".")
        )


@dataclass(frozen=True, slots=True)
class TranscriptSettings:
    """Hold validated operational policy; defaults preserve existing scraper behavior."""

    enabled: bool = True
    timeout_seconds: float = 20.0
    language: str = "vi"
    socket_timeout_seconds: float = 15.0
    deadline_reserve_seconds: float = 1.0
    failure_threshold: int = 3
    max_page_bytes: int = 5 * 1024 * 1024
    max_caption_bytes: int = 2 * 1024 * 1024
    max_event_bytes: int = 512 * 1024
    max_segments: int = 10000
    read_chunk_bytes: int = 16384
    user_agent: str = "Mozilla/5.0"
    accept_language: str = "vi-VN,vi;q=0.9,en;q=0.7"
    allowed_domains: tuple[str, ...] = (
        "youtube.com", "googlevideo.com", "tiktok.com", "tiktokcdn.com",
        "tiktokv.com", "byteoversea.com", "ibytedtos.com", "muscdn.com",
    )
    prefer_manual: bool = True
    preferred_format: str = "webvtt"
    # Concurrent transcript fetches per batch; kept low because a challenge opens the poll's circuit.
    workers: int = 4

    def __post_init__(self) -> None:
        """Reject invalid numeric budgets, language, headers or domains with safe field names."""

        for item in fields(self):
            name, value = item.name, getattr(self, item.name)
            if name in {"enabled", "prefer_manual"}:
                if type(value) is not bool:
                    raise ValueError(name.upper() + " must be boolean")
            elif name == "workers":
                if type(value) is not int or not 1 <= value <= MAX_WORKERS:
                    raise ValueError(f"WORKERS must be an integer from 1 to {MAX_WORKERS}")
            elif name.endswith(("_bytes", "_threshold")) or name == "max_segments":
                if type(value) is not int or value <= 0:
                    raise ValueError(name.upper() + " must be a positive integer")
            elif name.endswith("_seconds"):
                minimum = 0 if name == "deadline_reserve_seconds" else 0.1
                if type(value) not in {int, float} or not math.isfinite(value) or value < minimum:
                    raise ValueError(name.upper() + " must be a finite valid budget")
        if not re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*", self.language):
            raise ValueError("LANGUAGE must be a language code")
        if not re.fullmatch(r"[a-z0-9_]+", self.preferred_format):
            raise ValueError("PREFERRED_FORMAT must be a format name")
        for name in ("user_agent", "accept_language"):
            value = getattr(self, name)
            if not value or any(ord(char) < 32 or ord(char) > 126 for char in value):
                raise ValueError(name.upper() + " must be a nonempty ASCII header")
        if not self.allowed_domains or any(not valid_domain(value) for value in self.allowed_domains):
            raise ValueError("ALLOWED_DOMAINS must contain explicit DNS domains")

    @classmethod
    def from_environment(cls, source: str) -> "TranscriptSettings":
        """Load source-prefixed configuration without reading files or contacting services."""

        if source not in {"tiktok", "youtube"}:
            raise ValueError("Unsupported transcript configuration source")
        return environment_settings(cls, source.upper() + "_TRANSCRIPT_")
