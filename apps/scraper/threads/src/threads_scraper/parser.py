"""Map visible post cards using the rules proven by threads_experiment.py."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import unquote, urlsplit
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

COUNT_PATTERN = re.compile(r"(?<![\w.])([\d][\d.,]*(?:\s*[KMB])?)(?![\w.])", re.IGNORECASE)
METRIC_WORDS = {
    "likes": ("like", "likes", "thích"),
    "comments": ("reply", "replies", "comment", "trả lời"),
    "reposts": ("repost", "reposts", "đăng lại"),
    "quotes": ("quote", "quotes", "trích dẫn"),
}


def utc_now() -> str:
    """Return the current UTC observation time in canonical ISO 8601 form."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_count(value: str) -> int | None:
    """Parse the compact counters observed in the experiment, preserving missing values."""

    match = COUNT_PATTERN.search(value)
    if match is None:
        return None
    raw = match.group(1).replace(" ", "").upper()
    multiplier = {"K": 1000, "M": 1000000, "B": 1000000000}.get(raw[-1], 1)
    numeric = raw[:-1] if multiplier != 1 else raw
    numeric = numeric.replace(",", "").replace(".", "") if multiplier == 1 else numeric.replace(",", ".")
    try:
        return round(float(numeric) * multiplier)
    except ValueError:
        return None


def candidate_metric(label: str, nearby: str) -> tuple[str, int] | None:
    """Match a visible control and its bounded nearby counter to a metric name."""

    for metric, words in METRIC_WORDS.items():
        if any(word in label.casefold() for word in words):
            count = parse_count(label)
            if count is None and len(nearby) <= 35:
                count = parse_count(nearby)
            if count is not None:
                return metric, count
    return None


def public_post_identity(value: str, username: str) -> tuple[str, str] | None:
    """Accept only HTTPS Threads permalinks belonging to the exact target handle."""

    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}
        or parsed.username is not None or parsed.password is not None or port not in (None, 443)
    ):
        return None
    match = re.fullmatch(r"/@([^/]+)/post/([A-Za-z0-9_-]+)/?", parsed.path)
    if match is None or unquote(match.group(1)).casefold() != username.casefold():
        return None
    return f"https://www.threads.com{parsed.path.rstrip('/')}", match.group(2)


def normalized_time(value: object) -> str | None:
    """Normalize an explicit timezone-aware source timestamp without inventing one."""

    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def profile_metadata(title: str, body: str) -> dict[str, Any]:
    """Extract the profile title and follower label observed in the experiment."""

    name = re.sub(r"^\(\d+\)\s*", "", title.split(" (@", 1)[0]) if " (@" in title else None
    match = re.search(r"(?im)^([\d][\d.,]*(?:\s*[KMB])?)\s+followers$", body)
    return {"display_name": name, "followers": parse_count(match.group(1)) if match else None}


def card_event(
    card: dict[str, Any], username: str, profile: dict[str, Any], *, observed_at: str | None = None,
    query: str | None = None, feed: str | None = None,
) -> RawPostEvent | None:
    """Map one visible card directly to RawPostEvent, rejecting another author's card."""

    identity = public_post_identity(str(card.get("href", "")), username)
    if identity is None:
        return None
    timestamp = observed_at or utc_now()
    values: dict[str, int | None] = dict.fromkeys(
        ("views", "likes", "comments", "shares", "reposts", "quotes", "saves"),
    )
    reply_seen = False
    for control in card.get("controls", []):
        if not isinstance(control, dict):
            continue
        label = str(control.get("label") or "")
        nearby = str(control.get("nearby") or "")
        reply_seen |= label.casefold() in {"reply", "comment"}
        metric = candidate_metric(label, nearby)
        if metric is not None:
            values[metric[0]] = metric[1]
        elif label.casefold() in {"reply", "comment"} and not nearby.strip():
            # A complete card's empty Reply label was observed to represent zero.
            values["comments"] = 0
    metrics = None
    if any(value is not None for value in values.values()):
        metrics = {"observed_at": timestamp, "method": MetricMethod.AUTHENTICATED_WEB, **values}
    kind = card.get("contentType")
    content_type = ContentType.QUOTE if kind == "quote" else ContentType.POST
    if feed is not None:
        card_status = "parsed_feed_card"
        discovery_method = DiscoveryMethod.AUTHENTICATED_PROFILE_WEB
        discovery_scope = DiscoveryScope.EXPANDED
        discovery_target: str | None = f"feed:{feed}"
        collection_method = "threads_authenticated_feed_web"
    elif query is not None:
        card_status = "parsed_search_card"
        discovery_method = DiscoveryMethod.KEYWORD_SEARCH
        discovery_scope = DiscoveryScope.EXPANDED
        discovery_target = None
        collection_method = "threads_authenticated_search_web"
    else:
        card_status = "parsed_profile_card"
        discovery_method = DiscoveryMethod.AUTHENTICATED_PROFILE_WEB
        discovery_scope = DiscoveryScope.SEED
        discovery_target = username
        collection_method = "authenticated_profile_web"
    return RawPostEvent(
        schema_version=RAW_POST_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.THREADS,
        external_id=identity[1], content_type=content_type, url=identity[0],
        published_at=normalized_time(card.get("timestamp")), collected_at=timestamp,
        content={
            "title": None, "text": card.get("text") if isinstance(card.get("text"), str) else None,
            "tags": None, "language": None, "thumbnail_url": None, "duration_seconds": None,
            "media": [image_reference(url, role="attachment", position=index) for index, url in enumerate(card["images"])] if isinstance(card.get("images"), list) else None,
            "media_completeness": card.get("mediaCompleteness", "UNKNOWN"),
        },
        author={
            "external_id": None, "username": username, "display_name": profile.get("display_name"),
            "followers": profile.get("followers"), "verified": True if card.get("verified") is True else None,
        },
        metrics=metrics,
        discovery={
            "method": discovery_method,
            "scope": discovery_scope,
            "target": discovery_target, "query": query,
        },
        source_specific={
            "threads": {
                "published_at_raw": card.get("timestamp"),
                "web_status": card_status if reply_seen else f"{card_status}_partial",
                "collection_method": collection_method,
            },
        },
    )
