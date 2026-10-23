"""Validate scraper payloads before they enter Kafka."""

import json
from datetime import datetime, timezone
from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID

from trend_contracts import (
    Author,
    Content,
    ContentType,
    Discovery,
    DiscoveryMethod,
    DiscoveryScope,
    HealthStatus,
    MetricMethod,
    MetricsSnapshot,
    RAW_POST_SCHEMA_VERSION,
    RawPostEvent,
    Source,
    SOURCE_HEALTH_SCHEMA_VERSION,
    SourceHealthEvent,
)


METRIC_COUNTS = ("views", "likes", "comments", "shares", "reposts", "quotes", "saves")


def _object(value: object, path: str, fields: set[str], optional: set[str] | None = None) -> dict[str, object]:
    """Require a closed object with all mandatory fields at the given path."""

    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ValueError(f"{path} must be an object with string keys")
    missing = fields - value.keys()
    unknown = value.keys() - fields - (optional or set())
    if missing or unknown:
        raise ValueError(f"{path} has invalid fields: missing={sorted(missing)}, unknown={sorted(unknown)}")
    return value


def _string(value: object, path: str, nullable: bool = False, nonempty: bool = False) -> None:
    """Validate a string field, preserving explicit null when allowed."""

    if value is None and nullable:
        return
    if not isinstance(value, str) or (nonempty and not value.strip()):
        raise ValueError(f"{path} must be {'a nonempty ' if nonempty else 'a '}string")


def _count(value: object, path: str, nullable: bool = True) -> None:
    """Accept nonnegative observed integer counts while rejecting booleans."""

    if value is None and nullable:
        return
    if type(value) is not int or value < 0:
        raise ValueError(f"{path} must be a nonnegative integer")


def _enum(value: object, path: str, enum_type: type[StrEnum]) -> None:
    """Require a string accepted by the provided contract enum."""

    if not isinstance(value, str):
        raise ValueError(f"{path} is invalid")
    try:
        enum_type(value)
    except ValueError as error:
        raise ValueError(f"{path} is invalid") from error


def _utc(value: object, path: str, nullable: bool = False) -> datetime | None:
    """Require an ISO timestamp with an explicit UTC offset or Z suffix."""

    if value is None and nullable:
        return None
    _string(value, path, nonempty=True)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError(f"{path} must be an ISO UTC timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        raise ValueError(f"{path} must be an ISO UTC timestamp")
    return parsed


def _url(value: object, path: str) -> None:
    """Require an absolute public HTTP(S) URL without credentials."""

    _string(value, path, nonempty=True)
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"{path} must be an absolute HTTP(S) URL without credentials")


def validate_raw_post(event: RawPostEvent) -> None:
    """Reject malformed raw observations before they enter Kafka."""

    value = _object(event, "event", set(RawPostEvent.__required_keys__))
    if type(value["schema_version"]) is not int or value["schema_version"] != RAW_POST_SCHEMA_VERSION:
        raise ValueError(f"event.schema_version must be {RAW_POST_SCHEMA_VERSION}")
    for field in ("event_id", "external_id"):
        _string(value[field], f"event.{field}", nonempty=True)
    _enum(value["source"], "event.source", Source)
    _enum(value["content_type"], "event.content_type", ContentType)
    _url(value["url"], "event.url")
    _utc(value["published_at"], "event.published_at", nullable=True)
    _utc(value["collected_at"], "event.collected_at")

    content = _object(value["content"], "event.content", set(Content.__required_keys__))
    for field in ("title", "text", "language", "thumbnail_url"):
        _string(content[field], f"event.content.{field}", nullable=True)
    tags = content["tags"]
    if tags is not None and (not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags)):
        raise ValueError("event.content.tags must be a string array or null")
    _count(content["duration_seconds"], "event.content.duration_seconds")

    author = _object(value["author"], "event.author", set(Author.__required_keys__))
    for field in ("external_id", "username", "display_name"):
        _string(author[field], f"event.author.{field}", nullable=True)
    _count(author["followers"], "event.author.followers")
    if author["verified"] is not None and type(author["verified"]) is not bool:
        raise ValueError("event.author.verified must be a boolean or null")

    if value["metrics"] is not None:
        metrics = _object(value["metrics"], "event.metrics", set(MetricsSnapshot.__required_keys__))
        _utc(metrics["observed_at"], "event.metrics.observed_at")
        _enum(metrics["method"], "event.metrics.method", MetricMethod)
        for field in METRIC_COUNTS:
            _count(metrics[field], f"event.metrics.{field}")
        if all(metrics[field] is None for field in METRIC_COUNTS):
            raise ValueError("event.metrics must contain at least one observed count")

    discovery = _object(value["discovery"], "event.discovery", set(Discovery.__required_keys__))
    _enum(discovery["method"], "event.discovery.method", DiscoveryMethod)
    _enum(discovery["scope"], "event.discovery.scope", DiscoveryScope)
    _string(discovery["target"], "event.discovery.target", nullable=True)
    _string(discovery["query"], "event.discovery.query", nullable=True)
    if not isinstance(value["source_specific"], dict):
        raise ValueError("event.source_specific must be an object")
    try:
        json.dumps(value["source_specific"], allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ValueError("event.source_specific must contain finite JSON values") from error


def validate_source_health(event: SourceHealthEvent) -> None:
    """Validate a source health observation and its UUIDv7 replay identity."""

    value = _object(
        event,
        "health",
        set(SourceHealthEvent.__required_keys__),
        set(SourceHealthEvent.__optional_keys__),
    )
    if type(value["schema_version"]) is not int or value["schema_version"] != SOURCE_HEALTH_SCHEMA_VERSION:
        raise ValueError(f"health.schema_version must be {SOURCE_HEALTH_SCHEMA_VERSION}")
    try:
        event_uuid = UUID(value["event_id"])
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError("health.event_id must be a UUIDv7") from error
    if event_uuid.version != 7:
        raise ValueError("health.event_id must be a UUIDv7")
    _enum(value["source"], "health.source", Source)
    _enum(value["status"], "health.status", HealthStatus)
    observed_at = _utc(value["observed_at"], "health.observed_at")
    if "last_success_at" in value:
        success_at = _utc(value["last_success_at"], "health.last_success_at")
        if success_at > observed_at:
            raise ValueError("health.last_success_at cannot be later than health.observed_at")
