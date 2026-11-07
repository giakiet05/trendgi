"""Collect seed-channel YouTube uploads into the shared event schema."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen
from uuid import uuid4


API_ROOT = "https://www.googleapis.com/youtube/v3"
LOGGER = logging.getLogger(__name__)
DURATION_PATTERN = re.compile(r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$")


def utc_now() -> str:
    """Return the current UTC timestamp for one API observation."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def api_get(endpoint: str, params: dict[str, str], key: str) -> dict[str, Any]:
    """Fetch one YouTube API page and raise a contextual error on failure."""
    url = f"{API_ROOT}/{endpoint}?{urlencode({**params, 'key': key})}"
    try:
        with urlopen(url, timeout=30) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"YouTube {endpoint} failed with HTTP {exc.code}") from exc
    except (URLError, TimeoutError, ValueError) as exc:
        raise RuntimeError(f"YouTube {endpoint} failed: {type(exc).__name__}") from exc


def duration_seconds(value: str | None) -> int | None:
    """Convert a YouTube ISO-8601 duration to seconds, or retain unknown as null."""
    if value is None:
        return None
    match = DURATION_PATTERN.fullmatch(value)
    if match is None:
        return None
    parts = {name: int(number or 0) for name, number in match.groupdict().items()}
    return parts["days"] * 86400 + parts["hours"] * 3600 + parts["minutes"] * 60 + parts["seconds"]


def optional_int(data: dict[str, Any], name: str) -> int | None:
    """Preserve an unavailable API counter as null instead of observed zero."""
    value = data.get(name)
    return int(value) if value is not None else None


def video_event(video: dict[str, Any], seed_id: str, observed_at: str) -> dict[str, Any]:
    """Map one video response into a complete shared-schema observation."""
    snippet = video.get("snippet", {})
    details = video.get("contentDetails", {})
    statistics = video.get("statistics", {})
    thumbnails = snippet.get("thumbnails", {})
    thumbnail = next((thumbnails[name].get("url") for name in ("maxres", "high", "medium", "default") if name in thumbnails), None)
    tags = snippet.get("tags")
    published = snippet.get("publishedAt")
    video_id = video["id"]
    return {
        "schema_version": 1,
        "event_id": uuid4().hex,
        "source": "youtube",
        "external_id": video_id,
        "content_type": "video",
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": published,
        "collected_at": observed_at,
        "content": {
            "title": snippet.get("title"),
            "text": snippet.get("description"),
            "tags": tags,
            "language": snippet.get("defaultLanguage"),
            "thumbnail_url": thumbnail,
            "duration_seconds": duration_seconds(details.get("duration")),
        },
        "author": {
            "external_id": snippet.get("channelId"),
            "username": None,
            "display_name": snippet.get("channelTitle"),
            "followers": None,
            "verified": None,
        },
        "metrics": {
            "observed_at": observed_at,
            "method": "official_api",
            "views": optional_int(statistics, "viewCount"),
            "likes": optional_int(statistics, "likeCount"),
            "comments": optional_int(statistics, "commentCount"),
            "shares": None,
            "reposts": None,
            "quotes": None,
            "saves": None,
        },
        "discovery": {"method": "target_account", "scope": "seed", "target": seed_id, "query": None},
        "source_specific": {"youtube": {"api": "youtube_data_api_v3", "live_broadcast_content": snippet.get("liveBroadcastContent")}},
    }


def collect_seed(seed: dict[str, str], key: str, max_videos: int) -> list[dict[str, Any]]:
    """Fetch a seed's uploads playlist and current video snapshots, deduplicating IDs."""
    channel_id = seed["channel_id"]
    channel_data = api_get("channels", {"part": "snippet,contentDetails", "id": channel_id}, key)
    channels = channel_data.get("items", [])
    if len(channels) != 1:
        raise RuntimeError(f"Channel {channel_id} was not found")
    uploads = channels[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
    if not uploads:
        raise RuntimeError(f"Channel {channel_id} has no uploads playlist")
    video_ids: list[str] = []
    seen: set[str] = set()
    page_token: str | None = None
    while len(video_ids) < max_videos:
        params = {"part": "contentDetails", "playlistId": uploads, "maxResults": str(min(50, max_videos - len(video_ids)))}
        if page_token:
            params["pageToken"] = page_token
        page = api_get("playlistItems", params, key)
        for item in page.get("items", []):
            video_id = item.get("contentDetails", {}).get("videoId")
            if video_id and video_id not in seen:
                seen.add(video_id)
                video_ids.append(video_id)
        page_token = page.get("nextPageToken")
        if not page_token or not page.get("items"):
            break
    events: list[dict[str, Any]] = []
    for start in range(0, len(video_ids), 50):
        batch = api_get("videos", {"part": "snippet,contentDetails,statistics", "id": ",".join(video_ids[start:start + 50])}, key)
        observed_at = utc_now()
        for video in batch.get("items", []):
            if video.get("snippet", {}).get("channelId") != channel_id:
                LOGGER.warning("video_channel_mismatch video_id=%s seed=%s", video.get("id"), channel_id)
                continue
            events.append(video_event(video, channel_id, observed_at))
    return events


def main() -> int:
    """Run one collection attempt and write a separate JSONL snapshot per seed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=Path, default=Path(__file__).with_name("seeds.json"))
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).with_name("output"))
    parser.add_argument("--max-videos", type=int, default=50)
    parser.add_argument("--channel-id", help="Collect only one configured seed channel")
    args = parser.parse_args()
    if not 1 <= args.max_videos <= 500:
        parser.error("--max-videos must be between 1 and 500")
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key:
        parser.error("YOUTUBE_API_KEY is required")
    seeds = json.loads(args.seeds.read_text(encoding="utf-8"))
    if args.channel_id:
        seeds = [seed for seed in seeds if seed["channel_id"] == args.channel_id]
        if not seeds:
            parser.error("--channel-id is not present in the seed configuration")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    failures = 0
    for seed in seeds:
        try:
            events = collect_seed(seed, key, args.max_videos)
            output = args.output_dir / f"{run_id}-{seed['channel_id']}.jsonl"
            with output.open("x", encoding="utf-8") as stream:
                for event in events:
                    stream.write(json.dumps(event, ensure_ascii=False) + "\n")
            LOGGER.info("seed_collected channel=%s group=%s videos=%d output=%s", seed["channel_id"], seed["group"], len(events), output)
        except (RuntimeError, OSError, KeyError, ValueError) as exc:
            failures += 1
            LOGGER.error("seed_failed channel=%s error=%s", seed.get("channel_id"), exc)
    return 1 if failures else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    raise SystemExit(main())
