"""Bounded public TikTok profile experiment using the official profile embed."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import urllib.parse
import urllib.error
import urllib.request
from uuid import uuid4

from playwright.sync_api import Error as PlaywrightError, sync_playwright


def utc_now() -> str:
    """Return the current UTC instant in the shared event timestamp format."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def observed_count(value: object) -> int | None:
    """Keep an explicitly observed nonnegative count, including zero, or return null."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def fetch_profile_embed(username: str) -> str:
    """Fetch TikTok's documented oEmbed markup for one public creator profile."""
    profile_url = f"https://www.tiktok.com/@{username}"
    endpoint = "https://www.tiktok.com/oembed?" + urllib.parse.urlencode({"url": profile_url})
    request = urllib.request.Request(endpoint, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        payload = json.load(response)
    markup = payload.get("html")
    if not isinstance(markup, str) or "tiktok-embed" not in markup:
        raise ValueError("Profile oEmbed did not return creator markup")
    return markup


def discover_video_ids(page: object, username: str, limit: int) -> list[str]:
    """Read the video IDs exposed by the public creator embed without guessing pagination."""
    markup = fetch_profile_embed(username)
    page.set_content(f"<html><body>{markup}</body></html>", wait_until="domcontentloaded")
    frame = page.frame_locator('iframe[src*="/embed/@"]')
    frame.locator('a[href*="/video/"]').first.wait_for(timeout=20_000)
    links = frame.locator('a[href*="/video/"]').evaluate_all("(nodes) => nodes.map(node => node.href)")
    ids: list[str] = []
    seen: set[str] = set()
    for link in links:
        match = re.fullmatch(rf"/@{re.escape(username)}/video/(\d+)/?", urllib.parse.urlparse(link).path, re.IGNORECASE)
        if match and match.group(1) not in seen:
            seen.add(match.group(1))
            ids.append(match.group(1))
        if len(ids) >= limit:
            break
    return ids


def parse_search_links(text: str, limit: int) -> list[tuple[str, str]]:
    """Validate and deduplicate public video URLs observed in a browser search."""
    videos: list[tuple[str, str]] = []
    seen: set[str] = set()
    for line in text.splitlines():
        url = line.strip()
        if not url:
            continue
        parsed = urllib.parse.urlparse(url)
        match = re.fullmatch(r"/@([A-Za-z0-9._]{2,24})/video/(\d+)/?", parsed.path)
        if parsed.scheme != "https" or parsed.hostname not in {"www.tiktok.com", "tiktok.com"} or not match:
            raise ValueError(f"Invalid TikTok video URL in links file: {url}")
        username, video_id = match.groups()
        if video_id not in seen:
            seen.add(video_id)
            videos.append((username, video_id))
        if len(videos) >= limit:
            break
    return videos


def event_from_item(item: dict, username: str, rank: int, query: str | None = None, discovery_surface: str | None = None) -> dict:
    """Map one observed TikTok video detail into the shared event schema."""
    video_id = str(item.get("id") or "")
    if not video_id.isdecimal():
        raise ValueError("Video detail has no stable numeric ID")
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    author_stats = item.get("authorStats") if isinstance(item.get("authorStats"), dict) else {}
    stats = item.get("stats") if isinstance(item.get("stats"), dict) else {}
    video = item.get("video") if isinstance(item.get("video"), dict) else {}
    text_extra = item.get("textExtra") if isinstance(item.get("textExtra"), list) else []
    create_time = observed_count(item.get("createTime"))
    published_at = datetime.fromtimestamp(create_time, timezone.utc).isoformat().replace("+00:00", "Z") if create_time is not None else None
    now = utc_now()
    metrics_values = {
        "views": observed_count(stats.get("playCount")),
        "likes": observed_count(stats.get("diggCount")),
        "comments": observed_count(stats.get("commentCount")),
        "shares": observed_count(stats.get("shareCount")),
        "reposts": None,
        "quotes": None,
        "saves": observed_count(stats.get("collectCount")),
    }
    metrics = {"observed_at": now, "method": "public_web", **metrics_values} if any(value is not None for value in metrics_values.values()) else None
    cover = video.get("cover")
    return {
        "schema_version": 1,
        "event_id": uuid4().hex,
        "source": "tiktok",
        "external_id": video_id,
        "content_type": "video",
        "url": f"https://www.tiktok.com/@{username}/video/{video_id}",
        "published_at": published_at,
        "collected_at": now,
        "content": {
            "title": None,
            "text": item.get("desc") if isinstance(item.get("desc"), str) else None,
            "tags": [tag["hashtagName"] for tag in text_extra if isinstance(tag, dict) and isinstance(tag.get("hashtagName"), str)] or None,
            "language": None,
            "thumbnail_url": cover if isinstance(cover, str) else None,
            "duration_seconds": observed_count(video.get("duration")),
        },
        "author": {
            "external_id": str(author["id"]) if author.get("id") is not None else None,
            "username": author.get("uniqueId"),
            "display_name": author.get("nickname"),
            "followers": observed_count(author_stats.get("followerCount")),
            "verified": author.get("verified") if isinstance(author.get("verified"), bool) else None,
        },
        "metrics": metrics,
        "discovery": {"method": "keyword_search" if query else "target_account", "scope": "expanded" if query else "seed", "target": None if query else username, "query": query},
        "source_specific": {"tiktok": {"discovery_surface": discovery_surface or ("search_video_web" if query else "creator_oembed"), "result_rank": rank, "detail_surface": "public_video_web"}},
    }


def read_video_detail(page: object, username: str, video_id: str) -> dict:
    """Read embedded item data from a public video page and reject mismatched IDs."""
    url = f"https://www.tiktok.com/@{username}/video/{video_id}"
    response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
    if response is None or response.status >= 400:
        raise RuntimeError(f"Video page returned HTTP {response.status if response else 'none'}")
    script = page.locator('script[id="__UNIVERSAL_DATA_FOR_REHYDRATION__"]')
    if not script.count():
        raise RuntimeError("Video page has no embedded detail data")
    payload = json.loads(script.first.inner_text())
    detail = payload.get("__DEFAULT_SCOPE__", {}).get("webapp.video-detail", {})
    item = detail.get("itemInfo", {}).get("itemStruct", {})
    if str(item.get("id")) != video_id:
        raise RuntimeError("Embedded detail does not match the requested video ID")
    return item


def main() -> int:
    """Collect one bounded public profile and write mapped video events as JSONL."""
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--username")
    source.add_argument("--keyword")
    parser.add_argument("--links-file", type=Path, help="Browser-observed public video URLs for keyword search or creator profile")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).parent / "output")
    args = parser.parse_args()
    if args.username and not re.fullmatch(r"[A-Za-z0-9._]{2,24}", args.username):
        parser.error("--username must be a TikTok handle")
    if args.keyword and not args.links_file:
        parser.error("--keyword requires --links-file")
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")
    events: list[dict] = []
    failures: list[dict] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(locale="vi-VN")
        try:
            if args.links_file:
                video_refs = parse_search_links(args.links_file.read_text(encoding="utf-8"), args.limit)
                if args.username:
                    if any(username.casefold() != args.username.casefold() for username, _ in video_refs):
                        raise ValueError("Links file contains videos outside the requested creator profile")
            else:
                video_refs = [(args.username, video_id) for video_id in discover_video_ids(page, args.username, args.limit)]
            for rank, (username, video_id) in enumerate(video_refs, start=1):
                try:
                    item = read_video_detail(page, username, video_id)
                    events.append(event_from_item(item, username, rank, query=args.keyword, discovery_surface="profile_web" if args.username and args.links_file else None))
                except (RuntimeError, ValueError, json.JSONDecodeError, PlaywrightError) as error:
                    failures.append({"video_id": video_id, "error": str(error)})
                page.wait_for_timeout(1_000)
        except (RuntimeError, ValueError, PlaywrightError, urllib.error.URLError, OSError) as error:
            print(json.dumps({"source": args.keyword or args.username, "error": str(error)}), file=sys.stderr)
            return 1
        finally:
            browser.close()
    if not events:
        print(json.dumps({"source": args.keyword or args.username, "discovered": len(video_refs), "errors": failures}), file=sys.stderr)
        return 1
    args.output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = args.output_dir / f"{timestamp}-{'keyword' if args.keyword else args.username}.jsonl"
    with destination.open("w", encoding="utf-8") as output:
        for event in events:
            output.write(json.dumps(event, ensure_ascii=False) + "\n")
    print(json.dumps({"source": args.keyword or args.username, "discovered": len(video_refs), "saved": len(events), "failures": failures, "output": str(destination)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
