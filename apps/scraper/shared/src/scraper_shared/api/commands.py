"""Validate backend-owned targets and resolve immutable per-command settings."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator
from trend_contracts import Source


class ChannelConfig(BaseModel):
    """Hold closed source-specific channel metadata, checked before acceptance."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    group: str | None = None
    publisher_id: str | None = None
    rss_index_url: str | None = None
    feed_urls: tuple[str, ...] = ()
    default_timezone: str | None = None
    feed_path_prefixes: tuple[str, ...] = ()


class SeedTarget(BaseModel):
    """Describe a complete seed independent of scraper-local configuration files."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["SEED"]
    target_key: str
    display_name: str
    channel_config: ChannelConfig | None = None

    @field_validator("target_key", "display_name")
    @classmethod
    def nonempty_text(cls, value: str) -> str:
        """Trim required text or reject an empty target/display name."""

        value = value.strip()
        if not value:
            raise ValueError("seed identity and display name must not be empty")
        return value


class KeywordTarget(BaseModel):
    """Describe one canonical search phrase supplied by the backend."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: Literal["KEYWORD"]
    query: str

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        """Collapse whitespace and lowercase before enforcing the 200-character limit."""

        query = " ".join(value.split()).lower()
        if not 1 <= len(query) <= 200:
            raise ValueError("query must contain 1 to 200 characters")
        return query


class RuntimeOptions(BaseModel):
    """Allow only operational overrides, never credentials or process configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    seed_item_limit: int | None = Field(default=None, gt=0, strict=True)
    keyword_item_limit: int | None = Field(default=None, gt=0, strict=True)
    seed_timeout_seconds: float | None = Field(default=None, gt=0, strict=True)
    keyword_timeout_seconds: float | None = Field(default=None, gt=0, strict=True)
    poll_timeout_seconds: float | None = Field(default=None, gt=0, strict=True)
    request_timeout_seconds: float | None = Field(default=None, gt=0, strict=True)
    target_delay_seconds: float | None = Field(default=None, ge=0, strict=True)
    target_delay_min_seconds: float | None = Field(default=None, ge=0, strict=True)
    target_delay_max_seconds: float | None = Field(default=None, ge=0, strict=True)
    captcha_reload_rounds: int | None = Field(default=None, ge=0, le=10, strict=True)
    worker_count: int | None = Field(default=None, gt=0, strict=True)
    # Zero means no limit. It is also the scraper default, which the server sends back with every run.
    item_limit_per_feed: int | None = Field(default=None, ge=0, strict=True)
    download_images: bool | None = Field(default=None, strict=True)
    fetch_transcript: bool | None = Field(default=None, strict=True)
    fetch_comments: bool | None = Field(default=None, strict=True)
    comments_per_target: int | None = Field(default=None, gt=0, le=100, strict=True)
    comments_per_post: int | None = Field(default=None, gt=0, le=100, strict=True)


class PollCommand(BaseModel):
    """Require an explicit nonempty batch of backend-owned targets and optional overrides."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    command_id: str
    targets: tuple[Annotated[SeedTarget | KeywordTarget, Field(discriminator="kind")], ...] = Field(min_length=1)
    options: RuntimeOptions = Field(default_factory=RuntimeOptions)

    @field_validator("targets")
    @classmethod
    def unique_targets(cls, value: tuple[SeedTarget | KeywordTarget, ...]) -> tuple[SeedTarget | KeywordTarget, ...]:
        """Reject duplicate identities before applying platform-specific normalization."""

        identities = [(target.kind, target.target_key if isinstance(target, SeedTarget) else target.query) for target in value]
        if len(set(identities)) != len(identities):
            raise ValueError("targets must not contain duplicates")
        return value

    @field_validator("command_id")
    @classmethod
    def validate_command_id(cls, value: str) -> str:
        """Require lowercase canonical UUIDv7 text rather than normalizing its identity."""

        try:
            parsed = UUID(value)
        except (ValueError, AttributeError) as error:
            raise ValueError("command_id must be a canonical UUIDv7") from error
        if parsed.version != 7 or str(parsed) != value:
            raise ValueError("command_id must be a canonical UUIDv7")
        return value


_COMMON = {
    "seed_item_limit": "seed_limit", "keyword_item_limit": "keyword_limit",
    "seed_timeout_seconds": "seed_timeout_seconds", "keyword_timeout_seconds": "keyword_timeout_seconds",
    "poll_timeout_seconds": "poll_timeout_seconds",
    "download_images": "download_images",
}
OPTION_FIELDS: dict[Source, dict[str, str]] = {
    Source.THREADS: {**_COMMON, "target_delay_seconds": "delay_seconds"},
    Source.TIKTOK: {**_COMMON, "fetch_transcript": "fetch_transcript", "target_delay_min_seconds": "target_delay_min_seconds", "target_delay_max_seconds": "target_delay_max_seconds",
                    "captcha_reload_rounds": "captcha_reload_rounds"},
    Source.YOUTUBE: {
        **_COMMON, "fetch_transcript": "fetch_transcript",
        "fetch_comments": "fetch_comments", "comments_per_target": "comments_per_target", "comments_per_post": "comments_per_post",
        "request_timeout_seconds": "request_timeout_seconds", "target_delay_seconds": "delay_seconds",
    },
    Source.NEWS: {"request_timeout_seconds": "http_timeout_seconds", "worker_count": "workers", "item_limit_per_feed": "limit_per_feed"},
    Source.FACEBOOK: {**_COMMON, "target_delay_min_seconds": "target_delay_min_seconds", "target_delay_max_seconds": "target_delay_max_seconds"},
}


def runtime_defaults(source: Source, settings: object) -> dict[str, int | float | bool]:
    """Return only allowlisted runtime defaults, never process settings or secrets.

    The supplied settings are the validated startup dataclass. Missing attributes
    raise AttributeError instead of fabricating configuration values.
    """

    return {name: getattr(settings, field) for name, field in OPTION_FIELDS[source].items()}


def _news_config(config: ChannelConfig | None) -> ChannelConfig:
    """Validate RSS metadata and normalize fields without contacting remote hosts."""

    if config is None or "group" in config.model_fields_set or not config.publisher_id or not config.publisher_id.strip():
        raise ValueError("News requires publisher_id and RSS channel configuration")
    rss = config.rss_index_url.strip() if config.rss_index_url is not None else None
    feeds = tuple(url.strip() for url in config.feed_urls)
    if rss is None and not feeds:
        raise ValueError("News requires rss_index_url or feed_urls")
    for value in ((rss,) if rss is not None else ()) + feeds:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("RSS inputs must be absolute HTTPS URLs without credentials")
    if len(set(feeds)) != len(feeds):
        raise ValueError("feed_urls must be unique")
    timezone = config.default_timezone.strip() if config.default_timezone is not None else None
    if timezone is not None:
        if not timezone or timezone == "Local":
            raise ValueError("default_timezone must be an IANA timezone")
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError("default_timezone must be an IANA timezone") from error
    prefixes = tuple(value.strip() for value in config.feed_path_prefixes)
    if any(not value.startswith("/") for value in prefixes) or len(set(prefixes)) != len(prefixes):
        raise ValueError("feed_path_prefixes must be unique and begin with /")
    return config.model_copy(update={"publisher_id": config.publisher_id.strip(), "rss_index_url": rss,
                                     "feed_urls": feeds, "default_timezone": timezone, "feed_path_prefixes": prefixes})


def _normalize_seed(target: SeedTarget, source: Source) -> SeedTarget:
    """Validate the source-specific seed shape and return its canonical identity."""

    key, config = target.target_key, target.channel_config
    if source in {Source.THREADS, Source.TIKTOK}:
        key = key.removeprefix("@").lower()
        if not re.fullmatch(r"[a-z0-9._]+", key) or config is not None:
            raise ValueError("profile seeds require an exact handle and null channel_config")
    elif source == Source.FACEBOOK:
        # Page vanity names are case-insensitive letters, digits and dots; numeric Page IDs also match.
        # Public Groups are `groups/<numeric ID or vanity>`, the path of the Group URL.
        key = key.removeprefix("@").lower()
        if not re.fullmatch(r"[a-z0-9.]{2,100}|groups/[a-z0-9._-]{2,100}", key) or config is not None:
            raise ValueError("Facebook seeds require an exact Page name or groups/<group ID> and null channel_config")
    elif source == Source.YOUTUBE:
        if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", key):
            raise ValueError("YouTube requires an exact UC channel ID")
        if config is not None:
            if config.model_fields_set - {"group"}:
                raise ValueError("YouTube channel_config accepts only group")
            config = ChannelConfig(group=config.group.strip() if config.group is not None else None)
    else:
        key, config = key.lower(), _news_config(config)
    return target.model_copy(update={"target_key": key, "channel_config": config})


def prepare_command(command: PollCommand, source: Source, settings: object) -> PollCommand:
    """Freeze validated targets and effective environment-backed options before queueing.

    Invalid source fields, duplicate targets, or incompatible delay bounds raise
    ValueError; process-owned settings are never modified.
    """

    fields = OPTION_FIELDS[source]
    explicit = command.options.model_dump(exclude_none=True)
    if command.options.model_fields_set - fields.keys():
        raise ValueError("options contain fields unsupported by this source")
    targets = tuple(_normalize_seed(target, source) if isinstance(target, SeedTarget) else target for target in command.targets)
    identities = [(target.kind, target.target_key if isinstance(target, SeedTarget) else target.query) for target in targets]
    if len(set(identities)) != len(identities):
        raise ValueError("targets must not contain duplicates")
    if source == Source.NEWS and any(isinstance(target, KeywordTarget) for target in targets):
        raise ValueError("News does not support keyword targets")
    effective = runtime_defaults(source, settings)
    effective.update(explicit)
    # News environment uses zero to mean unlimited; explicit API limits stay positive.
    options = RuntimeOptions.model_construct(**effective)
    if source in {Source.TIKTOK, Source.FACEBOOK} and options.target_delay_min_seconds > options.target_delay_max_seconds:
        raise ValueError("target_delay_min_seconds must not exceed target_delay_max_seconds")
    return command.model_copy(update={"targets": targets, "options": options})


def command_settings[SettingsT](settings: SettingsT, command: PollCommand, source: Source) -> SettingsT:
    """Copy a frozen settings dataclass with only the approved per-command overrides."""

    values = command.options.model_dump(exclude_none=True)
    return replace(settings, **{field: values[name] for name, field in OPTION_FIELDS[source].items() if name in values})


def profile_targets(command: PollCommand) -> tuple[dict[str, str], dict[str, str]]:
    """Split validated profile targets and search queries into collector input maps."""

    seeds = {target.target_key: target.display_name for target in command.targets if isinstance(target, SeedTarget)}
    keywords = {f"keyword:{target.query}": target.query for target in command.targets if isinstance(target, KeywordTarget)}
    return seeds, keywords
