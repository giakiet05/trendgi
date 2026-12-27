"""Replay synthetic profile, search and feed pages in offline Chromium and time the collectors.

Every request is answered from memory, so nothing reaches Threads. The pages load `batch` cards at a time,
`delay` milliseconds after the scroll that asks for them, and fill the counters `counter_delay` milliseconds
after the card. Run the same command with two source trees on PYTHONPATH to compare two versions.

Usage (inside a Threads scraper image): python replay.py --label NAME
Prints one JSON line per page: seconds, posts, stop reason and share of posts with correct counters.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

from threads_scraper.collector import collect_feed, collect_keyword, collect_profile
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import BrowserError

PAGE = """<!doctype html><title>Example (@example) • Threads</title><header><div>42 followers</div></header><main></main>
<script>
const config = %s;
const main = document.querySelector('main');
let shown = 0, loading = false;
function add() {
    const until = Math.min(shown + config.batch, config.posts.length);
    for (; shown < until; shown++) {
        const post = config.posts[shown], card = document.createElement('article');
        card.style.height = '400px';
        card.innerHTML = `<a href="https://www.threads.com/@example/post/${post.id}">example</a>
            <time datetime="${post.at}">1h</time><p>Bài viết đang viral ${post.id}</p>
            <div><button><svg title="Like"></svg></button><span></span></div>
            <div><button><svg title="Reply"></svg></button><span></span></div>`;
        main.append(card);
        setTimeout(() => card.querySelectorAll('span').forEach(node => { node.textContent = '7'; }), config.counter_delay);
    }
    loading = false;
}
function ask(delay) { if (!loading && shown < config.posts.length) { loading = true; setTimeout(add, delay); } }
addEventListener('scroll', () => { if (innerHeight + scrollY >= document.body.scrollHeight - 50) ask(config.delay); });
ask(config.first_delay);
</script>"""


def posts(count: int, *, age_hours: float = 1, pinned: int = 0, old_after: int | None = None) -> list[dict]:
    """Return `count` posts, newest first.

    @param age_hours: Age of the recent posts.
    @param pinned: Number of year-old posts placed on top.
    @param old_after: Index from which posts are 300 hours old, or None for no old posts.
    """

    now = datetime.now(timezone.utc)
    result = []
    for index in range(count):
        age = 8760 if index < pinned else 300 if old_after is not None and index >= old_after else age_hours
        result.append({"id": f"p{index}", "at": (now - timedelta(hours=age)).isoformat().replace("+00:00", "Z")})
    return result


CASES = {
    "seed, 2 pinned, 3 new, then old": ("seed", dict(posts=posts(30, pinned=2, old_after=5), batch=5, first_delay=300, delay=600)),
    "seed, 8 posts then ends": ("seed", dict(posts=posts(8), batch=5, first_delay=300, delay=600)),
    "seed, no posts": ("seed", dict(posts=[], batch=5, first_delay=300, delay=600)),
    "seed, first cards after 7 s": ("seed", dict(posts=posts(30, old_after=3), batch=10, first_delay=7000, delay=600)),
    "seed, each batch after 7 s": ("seed", dict(posts=posts(20, old_after=12), batch=5, first_delay=300, delay=7000)),
    "keyword, 50 posts": ("keyword", dict(posts=posts(80), batch=10, first_delay=300, delay=600)),
    "feed, 60 posts, 25 s stall": ("feed", dict(posts=posts(60), batch=30, first_delay=300, delay=25000)),
    "feed, 120 posts, fast": ("feed", dict(posts=posts(120), batch=5, first_delay=300, delay=600)),
    "feed, 120 posts, slow": ("feed", dict(posts=posts(120), batch=5, first_delay=300, delay=1300)),
}


def answer_with(html: str):
    """Return a route handler that serves `html`; Playwright passes extra arguments to handlers with defaults."""

    def answer(route) -> None:
        """Serve the page from memory."""

        route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)

    return answer


def main() -> None:
    """Run every case once and print its result."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--counter-delay", type=int, default=200)
    args = parser.parse_args()
    stops: list[str] = []

    class StopReasons(logging.Handler):
        """Collect the stop reasons logged by the collector."""

        def emit(self, record: logging.LogRecord) -> None:
            """Keep the error code of `collection_stopped` records."""

            if record.getMessage() == "collection_stopped":
                stops.append(getattr(record, "error_code", ""))

    logger = logging.getLogger("scraper.threads")
    logger.setLevel(logging.INFO)
    logger.addHandler(StopReasons())
    logger.propagate = False
    base = ScraperSettings("example", "", seed_limit=50, keyword_limit=50, feed_enabled=True)
    settings = replace(base, feed_limit=120)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        for name, (kind, case) in CASES.items():
            html = PAGE % json.dumps({**case, "counter_delay": args.counter_delay})
            page.unroute_all()
            page.route("**/*", answer_with(html))
            stops.clear()
            started = time.monotonic()
            error = None
            try:
                if kind == "seed":
                    events = collect_profile(page, "example", settings)
                elif kind == "keyword":
                    events = collect_keyword(page, "viral", settings)
                else:
                    events = collect_feed(page, settings)
            except BrowserError as failure:
                events, error = getattr(failure, "events", []), failure.code
            correct = sum(event["metrics"]["likes"] == 7 and event["metrics"]["comments"] == 7 for event in events)
            print(json.dumps({"label": args.label, "case": name, "seconds": round(time.monotonic() - started, 1), "posts": len(events),
                              "correct_counters": correct, "stop": stops[-1] if stops else None, "error": error}), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
