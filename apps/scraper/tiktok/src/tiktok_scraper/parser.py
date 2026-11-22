"""Adapt the experiment's URL validation and embedded-detail mapping to shared contracts."""

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit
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


def utc_now() -> str:
    """Return an explicit UTC instant for a source observation."""

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def observed_count(value: object) -> int | None:
    """Keep observed nonnegative counts, including zero; never guess abbreviated numbers."""

    if type(value) is int and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        return int(value)
    return None


def video_reference(url: str) -> tuple[str, str] | None:
    """Return the exact handle/video ID from a public URL, or reject unrelated links."""

    parsed = urlsplit(url)
    try:
        valid = parsed.scheme == "https" and parsed.hostname in {"www.tiktok.com", "tiktok.com"} and parsed.port in (None, 443) and parsed.username is None and parsed.password is None
    except ValueError:
        return None
    match = re.fullmatch(r"/@([A-Za-z0-9._]{2,24})/video/([0-9]+)/?", parsed.path)
    return (match[1].lower(), match[2]) if valid and match else None


def video_event(item: dict, username: str, rank: int, observed_at: str, *, query: str | None = None,
                search_surface: str = "video") -> RawPostEvent:
    """Map observed video details, preserving missing values and original publication time."""

    if search_surface not in {"top", "video"}:
        raise ValueError("TikTok search surface must be top or video")
    video_id = str(item.get("id") or "")
    if not re.fullmatch(r"[0-9]+", video_id):
        raise ValueError("TikTok video detail has no stable numeric ID")
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    actual_username = author.get("uniqueId")
    if isinstance(actual_username, str) and actual_username.casefold() != username.casefold():
        raise ValueError("TikTok video author does not match the requested creator")
    stats = item.get("stats") if isinstance(item.get("stats"), dict) else {}
    author_stats = item.get("authorStats") if isinstance(item.get("authorStats"), dict) else {}
    video = item.get("video") if isinstance(item.get("video"), dict) else {}
    cover = video.get("cover") if isinstance(video.get("cover"), str) and video["cover"] else None
    extras = item.get("textExtra") if isinstance(item.get("textExtra"), list) else []
    created = observed_count(item.get("createTime"))
    try:
        published_at = datetime.fromtimestamp(created, timezone.utc).isoformat().replace("+00:00", "Z") if created is not None else None
    except (OverflowError, OSError, ValueError):
        published_at = None
    counts = {"views": observed_count(stats.get("playCount")), "likes": observed_count(stats.get("diggCount")), "comments": observed_count(stats.get("commentCount")), "shares": observed_count(stats.get("shareCount")), "saves": observed_count(stats.get("collectCount")), "reposts": None, "quotes": None}
    metrics = {"observed_at": observed_at, "method": MetricMethod.PUBLIC_WEB, **counts} if any(value is not None for value in counts.values()) else None
    language = item.get("textLanguage")
    return RawPostEvent(
        schema_version=RAW_POST_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.TIKTOK,
        external_id=video_id, content_type=ContentType.VIDEO, url=f"https://www.tiktok.com/@{username}/video/{video_id}",
        published_at=published_at, collected_at=observed_at,
        content={"title": None, "text": item.get("desc") if isinstance(item.get("desc"), str) else None, "tags": [tag["hashtagName"] for tag in extras if isinstance(tag, dict) and isinstance(tag.get("hashtagName"), str)] or None, "language": language if isinstance(language, str) else None, "thumbnail_url": cover, "duration_seconds": observed_count(video.get("duration")), "media": [image_reference(cover)] if cover else None, "media_completeness": "COMPLETE" if cover else "UNKNOWN"},
        author={"external_id": str(author["id"]) if type(author.get("id")) in (int, str) else None, "username": actual_username if isinstance(actual_username, str) else None, "display_name": author.get("nickname") if isinstance(author.get("nickname"), str) else None, "followers": observed_count(author_stats.get("followerCount")), "verified": author.get("verified") if type(author.get("verified")) is bool else None},
        metrics=metrics,
        discovery={"method": DiscoveryMethod.KEYWORD_SEARCH if query is not None else DiscoveryMethod.TARGET_ACCOUNT, "scope": DiscoveryScope.EXPANDED if query is not None else DiscoveryScope.SEED, "target": None if query is not None else username, "query": query},
        source_specific={"tiktok": {"discovery_surface": f"search_{search_surface}_web" if query is not None else "profile_web", "result_rank": rank, "item_surface": ("search_general_full_api" if search_surface == "top" else "search_item_full_api") if query is not None else "profile_item_list_api"}},
    )
