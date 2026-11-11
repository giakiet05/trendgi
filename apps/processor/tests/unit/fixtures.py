"""Build contract-valid raw events and stored observations for tests."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from uuid import uuid7

from trend_processor.preprocessing.records import KafkaRecord, parse_record

_BASE_EVENT = {
    "schema_version": 2,
    "event_id": "",
    "source": "youtube",
    "external_id": "abcdefghijk",
    "content_type": "video",
    "url": "https://www.youtube.com/watch?v=abcdefghijk",
    "published_at": "2026-11-07T02:00:00Z",
    "collected_at": "2026-11-07T03:00:00Z",
    "content": {
        "title": "Giá vàng biến động mạnh",
        "text": "Mô tả video về diễn biến thị trường vàng.",
        "tags": ["giá vàng"],
        "language": "vi",
        "thumbnail_url": "https://example.com/thumbnail.jpg",
        "duration_seconds": 4,
        "media": [],
        "media_completeness": "COMPLETE",
    },
    "author": {"external_id": "UC0000000000000000000000", "username": None, "display_name": "Kênh minh họa",
               "followers": None, "verified": None},
    "metrics": {"observed_at": "2026-11-07T03:00:00Z", "method": "official_api", "views": 150000, "likes": 12000,
                "comments": 800, "shares": None, "reposts": None, "quotes": None, "saves": None},
    "discovery": {"method": "target_account", "scope": "seed", "target": "UC0000000000000000000000", "query": None},
    "source_specific": {"youtube": {"api": "youtube_data_api_v3"}},
}

TOPIC_BY_SOURCE = {"youtube": "raw-youtube", "news": "raw-news", "tiktok": "raw-tiktok", "threads": "raw-threads"}


def raw_event(**overrides: object) -> dict:
    """Return a valid raw v2 event with a fresh event ID and top-level overrides."""

    event = copy.deepcopy(_BASE_EVENT)
    event["event_id"] = str(uuid7())
    event.update(copy.deepcopy(overrides))
    return event


def transcript(status: str = "SUCCESS", text: str | None = "Giá vàng hôm nay giảm mạnh.") -> dict:
    """Return a contract-valid transcript object for the given status."""

    success = status == "SUCCESS"
    return {
        "status": status,
        "language": "vi" if success else None,
        "is_generated": True if success else None,
        "provenance": "youtube_player_android_caption_tracks" if success else None,
        "observed_at": "2026-11-07T03:00:01Z",
        "text": text if success else None,
        "error_code": "TIMEOUT" if status == "FAILED" else None,
    }


def news_event(**overrides: object) -> dict:
    """Return a valid RSS news event (no metrics, no transcript)."""

    content = {"title": "Bão số 9 đổ bộ", "text": "Tóm tắt bài báo về bão.", "tags": None, "language": "vi",
               "thumbnail_url": None, "duration_seconds": None, "media": None, "media_completeness": "UNKNOWN"}
    base = {
        "source": "news", "external_id": "https://vnexpress.net/bao-so-9", "content_type": "article",
        "url": "https://vnexpress.net/bao-so-9", "content": content, "metrics": None,
        "author": {"external_id": "vnexpress", "username": None, "display_name": "VnExpress", "followers": None, "verified": None},
        "discovery": {"method": "rss", "scope": "seed", "target": "https://vnexpress.net/rss", "query": None},
        "source_specific": {},
    }
    base.update(overrides)
    return raw_event(**base)


def observation(event: dict, offset: int = 0, partition: int = 0) -> dict:
    """Convert a raw event into the stored observation document."""

    result = parse_record(
        KafkaRecord(TOPIC_BY_SOURCE[event["source"]], partition, offset, json.dumps(event).encode()),
        run_id="run-1",
        stored_at=datetime(2026, 11, 11, tzinfo=timezone.utc),
    )
    assert isinstance(result, dict), result
    return result
