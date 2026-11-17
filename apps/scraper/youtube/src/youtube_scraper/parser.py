"""Adapt the experiment's duration, metric, and video mapping to trend_contracts."""

import re
from datetime import datetime, timezone
from uuid import uuid7

from scraper_shared.media import image_reference
from trend_contracts import (
    RAW_POST_SCHEMA_VERSION,
    ContentType,
    DiscoveryMethod,
    DiscoveryScope,
    MetricMethod,
    RawPostEvent,
    Source,
)

DURATION_PATTERN = re.compile(r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$")


def utc_now() -> str:
    """Return an explicit UTC timestamp for one API observation."""

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def duration_seconds(value: str | None) -> int | None:
    """Reuse the experiment's ISO duration conversion while retaining unknown as null."""

    match = DURATION_PATTERN.fullmatch(value) if isinstance(value, str) else None
    if match is None or not any(match.groupdict().values()):
        return None
    parts = {name: int(number or 0) for name, number in match.groupdict().items()}
    return parts["days"] * 86400 + parts["hours"] * 3600 + parts["minutes"] * 60 + parts["seconds"]


def optional_int(data: dict, name: str) -> int | None:
    """Preserve missing counts as null and reject invalid or negative API counters."""

    value = data.get(name)
    if value is None:
        return None
    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    raise ValueError("YouTube API counter must be a nonnegative integer")


def _published_at(value: object) -> str | None:
    """Normalize an observed timestamp to UTC or keep an unknown/malformed value null."""

    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def video_event(video: dict, seed_id: str | None, observed_at: str, *, query: str | None = None) -> RawPostEvent:
    """Map an experiment-shaped video response into a validated seed/search observation."""

    video_id = video.get("id")
    if not isinstance(video_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("YouTube video must contain a valid video ID")
    snippet = video.get("snippet", {})
    details = video.get("contentDetails", {})
    statistics = video.get("statistics", {})
    if not all(isinstance(value, dict) for value in (snippet, details, statistics)):
        raise ValueError("YouTube video metadata must contain objects")
    thumbnails = snippet.get("thumbnails", {})
    if not isinstance(thumbnails, dict):
        raise ValueError("YouTube thumbnails must be an object")
    thumbnail = next((thumbnails[name].get("url") for name in ("maxres", "high", "medium", "default") if isinstance(thumbnails.get(name), dict) and isinstance(thumbnails[name].get("url"), str) and thumbnails[name]["url"]), None)
    counts = {
        "views": optional_int(statistics, "viewCount"), "likes": optional_int(statistics, "likeCount"),
        "comments": optional_int(statistics, "commentCount"), "shares": None, "reposts": None, "quotes": None, "saves": None,
    }
    metrics = {"observed_at": observed_at, "method": MetricMethod.OFFICIAL_API, **counts} if any(value is not None for value in counts.values()) else None
    return RawPostEvent(
        schema_version=RAW_POST_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.YOUTUBE,
        external_id=video_id, content_type=ContentType.VIDEO,
        url=f"https://www.youtube.com/watch?v={video_id}",
        published_at=_published_at(snippet.get("publishedAt")), collected_at=observed_at,
        content={
            "title": snippet.get("title"), "text": snippet.get("description"), "tags": snippet.get("tags"),
            "language": snippet.get("defaultLanguage"), "thumbnail_url": thumbnail,
            "duration_seconds": duration_seconds(details.get("duration")),
            "media": [image_reference(thumbnail)] if thumbnail else None,
            "media_completeness": "COMPLETE" if thumbnail else "UNKNOWN",
        },
        author={
            "external_id": snippet.get("channelId"), "username": None, "display_name": snippet.get("channelTitle"),
            "followers": None, "verified": None,
        },
        metrics=metrics,
        discovery={
            "method": DiscoveryMethod.KEYWORD_SEARCH if query is not None else DiscoveryMethod.TARGET_ACCOUNT,
            "scope": DiscoveryScope.EXPANDED if query is not None else DiscoveryScope.SEED,
            "target": None if query is not None else seed_id, "query": query,
        },
        source_specific={"youtube": {"api": "youtube_data_api_v3", "live_broadcast_content": snippet.get("liveBroadcastContent")}},
    )
