"""Discover TikTok search or creator videos with a visible persistent browser."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import re
from urllib.parse import quote

from playwright.sync_api import Error as PlaywrightError, Page, sync_playwright

from tiktok_experiment import parse_search_links


CHALLENGE_MARKERS = (
    "drag the slider",
    "slide to verify",
    "verify to continue",
    "complete the puzzle",
    "kéo thanh trượt",
    "trượt để xác minh",
)


def page_has_challenge(page: Page) -> bool:
    """Return whether the visible page contains a known verification challenge."""
    body = page.locator("body").inner_text(timeout=5_000).lower()
    return any(marker in body for marker in CHALLENGE_MARKERS)


def read_video_links(page: Page, limit: int) -> list[str]:
    """Read and deduplicate canonical video links currently present in the DOM."""
    hrefs = page.locator('a[href*="/video/"]').evaluate_all(
        "nodes => nodes.map(node => node.href)"
    )
    validated = parse_search_links("\n".join(hrefs), limit)
    return [f"https://www.tiktok.com/@{username}/video/{video_id}" for username, video_id in validated]


def wait_for_challenge_resolution(page: Page, seconds: int) -> bool:
    """Wait for a human to clear a visible challenge without interacting with it."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        page.wait_for_timeout(2_000)
        if not page_has_challenge(page):
            return True
    return False


def discover_links(page: Page, keyword: str | None, limit: int, max_scrolls: int, challenge_wait_seconds: int = 0, username: str | None = None) -> tuple[list[str], str]:
    """Scroll one search or creator page and return links plus a bounded stop reason."""
    if bool(keyword) == bool(username):
        raise ValueError("Specify exactly one keyword or username")
    url = f"https://www.tiktok.com/@{username}" if username else f"https://www.tiktok.com/search/video?q={quote(keyword)}"
    response = page.goto(url, wait_until="domcontentloaded", timeout=45_000)
    if response is None or response.status >= 400:
        raise RuntimeError(f"Discovery page returned HTTP {response.status if response else 'none'}")
    page.wait_for_timeout(4_000)
    page.mouse.move(800, 650)
    observed: dict[str, str] = {}
    stagnant = 0
    challenge_resolved = False
    for scroll_index in range(max_scrolls + 1):
        if page_has_challenge(page):
            if challenge_resolved or challenge_wait_seconds == 0 or not wait_for_challenge_resolution(page, challenge_wait_seconds):
                return list(observed.values()), "challenge"
            challenge_resolved = True
        previous_count = len(observed)
        for link in read_video_links(page, limit):
            if username and link.split('/@', 1)[-1].split('/', 1)[0].casefold() != username.casefold():
                continue
            observed.setdefault(link.rsplit("/", 1)[-1], link)
        if len(observed) > previous_count:
            stagnant = 0
        else:
            stagnant += 1
        if len(observed) >= limit:
            return list(observed.values())[:limit], "limit"
        if scroll_index == max_scrolls:
            return list(observed.values()), "max_scrolls"
        if stagnant >= 6:
            return list(observed.values()), "no_new_links"
        page.mouse.wheel(0, 1_200)
        page.wait_for_timeout(2_000)
    return list(observed.values()), "max_scrolls"


def main() -> int:
    """Run one visible discovery and persist observed links without solving challenges."""
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--keyword")
    source.add_argument("--username")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--max-scrolls", type=int, default=30)
    parser.add_argument("--challenge-wait-seconds", type=int, default=0)
    parser.add_argument("--profile-dir", type=Path, default=Path(__file__).parent / ".browser-profile")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).parent / "output")
    args = parser.parse_args()
    if args.keyword is not None and not args.keyword.strip():
        parser.error("--keyword must not be empty")
    if args.username and not re.fullmatch(r"[A-Za-z0-9._]{2,24}", args.username):
        parser.error("--username must be a TikTok handle")
    if args.limit < 1 or args.max_scrolls < 0 or args.challenge_wait_seconds < 0:
        parser.error("--limit must be positive; scroll and challenge waits must be nonnegative")
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                str(args.profile_dir), headless=False, viewport={"width": 1280, "height": 900}, locale="vi-VN"
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                links, stop_reason = discover_links(page, args.keyword, args.limit, args.max_scrolls, args.challenge_wait_seconds, args.username)
            finally:
                context.close()
    except (PlaywrightError, RuntimeError, ValueError, OSError) as error:
        print(json.dumps({"status": "error", "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    summary = {"keyword": args.keyword, "username": args.username, "links": len(links), "stop_reason": stop_reason}
    if links:
        args.output_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = args.output_dir / f"{stamp}-{'profile-' + args.username if args.username else 'search'}-links.txt"
        destination.write_text("\n".join(links) + "\n", encoding="utf-8")
        summary["output"] = str(destination)
    print(json.dumps(summary, ensure_ascii=False))
    return 2 if stop_reason == "challenge" else (0 if links else 1)


if __name__ == "__main__":
    raise SystemExit(main())
