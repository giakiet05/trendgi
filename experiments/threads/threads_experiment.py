"""Collect Threads posts through the API and enrich them from public web pages."""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

API_ROOT = "https://graph.threads.net/v1.0"
API_FIELDS = "id,text,username,timestamp,permalink,has_replies,media_type,is_quote_post,quoted_post,reposted_post,owner,thumbnail_url"
METRIC_WORDS = {
    "likes": ("like", "likes", "thích"),
    "replies": ("reply", "replies", "comment", "trả lời"),
    "reposts": ("repost", "reposts", "đăng lại"),
    "quotes": ("quote", "quotes", "trích dẫn"),
}
COUNT_PATTERN = re.compile(r"(?<![\w.])([\d][\d.,]*(?:\s*[KMB])?)(?![\w.])", re.IGNORECASE)


def read_token(path: Path) -> str:
    """Read a token from a private file without printing it or its location."""
    token = path.expanduser().read_text(encoding="utf-8").strip()
    if not token:
        raise ValueError("Token file is empty")
    return token


def api_get(path: str, params: dict[str, str], token: str) -> dict[str, Any]:
    """Fetch one Threads API response using a bearer token header."""
    url = f"{API_ROOT}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        try:
            payload = json.load(error)
            detail = payload.get("error", {}).get("message", f"HTTP {error.code}")
        except (ValueError, AttributeError):
            detail = f"HTTP {error.code}"
        raise RuntimeError(f"Threads API rejected {path}: {detail}") from error
    if not isinstance(payload, dict):
        raise ValueError("Threads API returned a non-object response")
    return payload


def discover_posts(mine: bool, username: str | None, keyword: str | None, limit: int, token: str, max_pages: int = 1) -> list[dict[str, Any]]:
    """Fetch bounded API pages while deduplicating post IDs within a discovery run."""
    if mine:
        path = "me/threads"
        params = {"fields": API_FIELDS}
    elif username:
        path = "profile_posts"
        params = {"username": username.lstrip("@"), "fields": API_FIELDS}
    else:
        path = "keyword_search"
        params = {
            "q": keyword or "",
            "search_type": "RECENT",
            "search_mode": "KEYWORD",
            "fields": API_FIELDS,
        }
    posts: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor: str | None = None
    for _ in range(max_pages):
        request_params = {**params, "limit": str(min(100, limit - len(posts)))}
        if cursor is not None:
            request_params["after"] = cursor
        payload = api_get(path, request_params, token)
        data = payload.get("data", [])
        if not isinstance(data, list):
            raise ValueError("Threads API response has no data list")
        for item in data:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            post_id = str(item["id"])
            if post_id not in seen_ids:
                posts.append(item)
                seen_ids.add(post_id)
            if len(posts) >= limit:
                return posts
        next_cursor = payload.get("paging", {}).get("cursors", {}).get("after")
        if not data or not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return posts


def lookup_profile(username: str, token: str) -> dict[str, Any]:
    """Read public profile metadata for an exact seed username; reject mismatched profiles."""
    profile = api_get("profile_lookup", {"username": username}, token)
    if profile.get("username", "").lower() != username.lower():
        raise ValueError(f"Threads profile lookup returned a different username for {username}")
    return profile


def public_post_identity(value: str, username: str) -> tuple[str, str] | None:
    """Validate a public post link for one seed and return its canonical URL and shortcode."""
    url = valid_post_url(value)
    if url is None:
        return None
    path = urllib.parse.urlparse(url).path
    match = re.fullmatch(r"/@([^/]+)/post/([A-Za-z0-9_-]+)/?", path)
    if match is None or urllib.parse.unquote(match.group(1)).casefold() != username.casefold():
        return None
    return url.split("?", 1)[0], match.group(2)


def discover_public_posts(page: Any, username: str | None, limit: int, max_scrolls: int = 20, query: str | None = None, authenticated: bool = False, search_sort: str = "top") -> list[dict[str, Any]]:
    """Read profile or keyword-result cards through the requested scroll count."""
    target_url = (
        f"https://www.threads.com/search?{urllib.parse.urlencode({'q': query, **({'filter': 'recent'} if search_sort == 'recent' else {})})}"
        if query else f"https://www.threads.com/@{urllib.parse.quote(username or '', safe='._')}"
    )
    label = f"keyword {query}" if query else username
    response = page.goto(target_url, wait_until="domcontentloaded", timeout=25_000)
    if response and response.status == 429:
        raise RuntimeError(f"Threads web collection rate limited (HTTP 429) for {label}")
    if response and response.status >= 400:
        raise RuntimeError(f"Threads web collection returned HTTP {response.status} for {label}")
    page.wait_for_timeout(2_500)
    title = page.title()
    body_text = page.locator("body").inner_text()
    display_name = re.sub(r"^\(\d+\)\s*", "", title.split(" (@", 1)[0]) if not query and " (@" in title else None
    follower_match = re.search(r"(?im)^([\d][\d.,]*(?:\s*[KMB])?)\s+followers$", body_text) if not query else None
    followers = parse_count(follower_match.group(1)) if follower_match else None
    posts_by_id: dict[str, dict[str, Any]] = {}
    for scroll_index in range(max_scrolls + 1):
        cards = page.locator('a[href*="/post/"]').evaluate_all(r"""(links, config) => {
        const expectedUsername = config.expectedUsername;
        const results = [];
        const seen = new Set();
        const normalize = value => (value || '').replace(/\\s+/g, ' ').trim();
        for (const link of links) {
            let parsed;
            try { parsed = new URL(link.href); } catch { continue; }
            const match = parsed.pathname.match(new RegExp('^/@([^/]+)/post/([A-Za-z0-9_-]+)/?$'));
            if (!match) continue;
            const cardUsername = decodeURIComponent(match[1]);
            if (expectedUsername && cardUsername.toLowerCase() !== expectedUsername.toLowerCase()) continue;
            if (seen.has(match[2])) continue;
            let card = link;
            for (let depth = 0; depth < 10 && card; depth++, card = card.parentElement) {
                if (!card.querySelector('time') ||
                    !card.querySelector('[title="Like"], [title="Reply"], [title="Comment"], [title="Repost"], [title="Quote"]')) continue;
                break;
            }
            if (!card) continue;
            const time = card.querySelector('time');
            const timeText = normalize(time?.textContent);
            const ignored = new Set([
                cardUsername.toLowerCase(), timeText.toLowerCase(), 'translate', 'see translation',
                "sorry, we're having trouble playing this video.", 'learn more'
            ]);
            const content = [];
            for (const node of card.querySelectorAll('span, div, p')) {
                if (node.children.length !== 0) continue;
                const value = normalize(node.textContent);
                const lowered = value.toLowerCase();
                if (!value || ignored.has(lowered) || /^\d[\d.,]*(?:\s*[KMB])?$/i.test(value)) continue;
                if (!content.includes(value)) content.push(value);
            }
            const controls = [...card.querySelectorAll('[title="Like"], [title="Reply"], [title="Comment"], [title="Repost"], [title="Quote"]')]
                .map(control => ({
                    label: control.getAttribute('title'),
                    nearby: normalize(control.parentElement?.parentElement?.innerText || control.parentElement?.innerText).slice(0, 35)
                }));
            const relatedPosts = [...card.querySelectorAll('a[href*="/post/"]')]
                .map(item => {
                    try { return new URL(item.href).pathname.match(/\/post\/([A-Za-z0-9_-]+)\/?$/)?.[1] ?? null; }
                    catch { return null; }
                })
                .filter(Boolean);
            results.push({
                href: `${parsed.origin}${parsed.pathname}`,
                username: cardUsername,
                shortcode: match[2],
                timestamp: time?.getAttribute('datetime') ?? null,
                text: content.join('\n') || null,
                controls,
                contentType: relatedPosts.some(value => value !== match[2]) ? 'quote' : 'post',
                verified: Boolean(card.querySelector('[title="Verified"]'))
            });
            seen.add(match[2]);
        }
        return results;
        }""", {"expectedUsername": username})
        for card in cards:
            card_username = str(card.get("username") or username or "")
            identity = public_post_identity(str(card.get("href", "")), card_username)
            if identity is None:
                continue
            url, shortcode = identity
            if shortcode in posts_by_id:
                continue
            observation = api_only_observation({"id": shortcode})
            observation["collection_method"] = "threads_authenticated_search_web" if query and authenticated else "threads_public_profile_web"
            reply_control_seen = False
            for control in card.get("controls", []):
                label = str(control.get("label", ""))
                nearby = str(control.get("nearby", ""))
                if label.casefold() in {"reply", "comment"}:
                    reply_control_seen = True
                parsed = candidate_metric(label, nearby)
                if parsed:
                    observation[parsed[0]] = parsed[1]
                    observation["metric_methods"][parsed[0]] = "public_profile_web"
                elif label.casefold() in {"reply", "comment"} and not nearby.strip():
                    # Threads renders an empty Reply counter for an observed zero on a complete post card.
                    observation["replies"] = 0
                    observation["metric_methods"]["replies"] = "public_profile_web"
            observation["web_status"] = "parsed_profile_card" if reply_control_seen else "parsed_profile_card_partial"
            posts_by_id[shortcode] = {
                "id": shortcode,
                "shortcode": shortcode,
                "username": card_username,
                "permalink": url,
                "timestamp": card.get("timestamp"),
                "text": card.get("text"),
                "media_type": None,
                "content_type": card.get("contentType") if card.get("contentType") in {"post", "quote"} else None,
                "browser_only": True,
                "_observation": observation,
                "_profile": {
                    "username": card_username,
                    "name": display_name,
                    "follower_count": followers,
                    "is_verified": True if card.get("verified") else None,
                },
            }
            if len(posts_by_id) >= limit:
                break
        if len(posts_by_id) >= limit or scroll_index >= max_scrolls:
            break
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(1_500)
    posts = list(posts_by_id.values())[:limit]
    if not posts:
        raise RuntimeError(f"Threads page exposed no posts for {label}")
    return posts


def own_post_insights(post_id: str, token: str) -> dict[str, int]:
    """Read lifetime metrics for one post owned by the authenticated user."""
    payload = api_get(f"{post_id}/insights", {"metric": "views,likes,replies,reposts,quotes,shares"}, token)
    values: dict[str, int] = {}
    for item in payload.get("data", []):
        if not isinstance(item, dict):
            continue
        measurements = item.get("values", [])
        if measurements and isinstance(measurements[0], dict) and isinstance(measurements[0].get("value"), int):
            values[str(item.get("name"))] = measurements[0]["value"]
    return values


def post_type(post: dict[str, Any]) -> str | None:
    """Distinguish an authored post, a quote post, and a repost facade."""
    if post.get("browser_only"):
        return post.get("content_type") if post.get("content_type") in {"post", "quote", "repost"} else None
    if post.get("media_type") == "REPOST_FACADE" or post.get("reposted_post"):
        return "repost"
    if post.get("is_quote_post"):
        return "quote"
    return "post"


def valid_post_url(value: str) -> str | None:
    """Accept only public Threads post permalinks returned by the API."""
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or parsed.hostname not in {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}:
        return None
    if not re.fullmatch(r"/@[^/]+/post/[A-Za-z0-9_-]+/?", parsed.path):
        return None
    return urllib.parse.urlunparse(("https", "www.threads.com", parsed.path, "", "hl=en", ""))


def parse_count(value: str) -> int | None:
    """Parse a visible compact counter such as 1.2K or 1,234."""
    match = COUNT_PATTERN.search(value)
    if match is None:
        return None
    raw = match.group(1).replace(" ", "").upper()
    multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}.get(raw[-1], 1)
    numeric = raw[:-1] if multiplier != 1 else raw
    if multiplier == 1:
        numeric = numeric.replace(",", "").replace(".", "")
    else:
        numeric = numeric.replace(",", ".")
    try:
        return round(float(numeric) * multiplier)
    except ValueError:
        return None


def candidate_metric(label: str, nearby: str) -> tuple[str, int] | None:
    """Classify a short browser label and parse its adjacent counter."""
    lowered = label.casefold()
    for metric, words in METRIC_WORDS.items():
        if any(word in lowered for word in words):
            count = parse_count(label)
            if count is None and len(nearby) <= 35:
                count = parse_count(nearby)
            if count is not None:
                return metric, count
    return None


def collect_page(page: Any, post: dict[str, Any], evidence_dir: Path) -> dict[str, Any]:
    """Render one post and extract only counters visible on its public page."""
    permalink = str(post.get("permalink", ""))
    url = valid_post_url(permalink)
    observed_at = datetime.now(timezone.utc).isoformat()
    result: dict[str, Any] = {
        "post_id": post.get("id"),
        "post_type": post_type(post),
        "reposted_post_id": (post.get("reposted_post") or {}).get("id"),
        "quoted_post_id": (post.get("quoted_post") or {}).get("id"),
        "username": post.get("username"),
        "text": post.get("text"),
        "published_at": post.get("timestamp"),
        "permalink": permalink,
        "observed_at": observed_at,
        "likes": None,
        "replies": None,
        "reposts": None,
        "quotes": None,
        "views": None,
        "shares": None,
        "metric_methods": {},
        "collection_method": "threads_api_plus_public_web",
        "web_status": "unvisited",
    }
    if url is None:
        result["web_status"] = "invalid_permalink"
        return result
    if result["post_type"] == "repost":
        result["web_status"] = "repost_facade"
        return result
    try:
        response = page.goto(url, wait_until="domcontentloaded", timeout=25_000)
        result["web_http_status"] = response.status if response else None
        if response and response.status == 429:
            result["web_status"] = "rate_limited"
            return result
        if response and response.status >= 400:
            result["web_status"] = "http_error"
            return result
        page.wait_for_timeout(2_000)
        target_text = str(post.get("text") or page.title())
        labels = page.locator("body").evaluate("""(body, targetText) => {
            const normalize = text => (text || '').replace(/\\s+/g, ' ').trim();
            const matches = [...body.querySelectorAll('span, div, p')]
                .filter(node => node.children.length === 0 && normalize(node.textContent) === normalize(targetText));
            for (const match of matches) {
                let container = match;
                for (let depth = 0; depth < 9 && container; depth++, container = container.parentElement) {
                    if (!container.querySelector('[title="Like"]')) continue;
                    const controls = [...container.querySelectorAll('[title="Like"], [title="Reply"], [title="Comment"], [title="Repost"], [title="Quote"]')];
                    if (controls.length < 3 || controls.length > 5) continue;
                    return controls.map(control => ({
                        label: control.getAttribute('title'),
                        nearby: (control.parentElement?.parentElement?.innerText || control.parentElement?.innerText || '').trim().slice(0, 35)
                    }));
                }
            }
            return [];
        }""", target_text)
        candidates: dict[str, set[int]] = {metric: set() for metric in METRIC_WORDS}
        for item in labels:
            parsed = candidate_metric(item["label"], item["nearby"])
            if parsed:
                candidates[parsed[0]].add(parsed[1])
        for metric, values in candidates.items():
            if len(values) == 1:
                result[metric] = next(iter(values))
                result["metric_methods"][metric] = "public_web"
        result["web_status"] = "parsed" if any(result[metric] is not None for metric in METRIC_WORDS) else "no_public_counters"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        evidence_path = evidence_dir / f"{post.get('id', 'unknown')}.json"
        evidence_path.write_text(json.dumps({"url": url, "title": page.title(), "labels": labels[:300], "visible_text": page.locator("body").inner_text()[:5_000]}, ensure_ascii=False, indent=2), encoding="utf-8")
        result["evidence_file"] = str(evidence_path)
    except Exception as error:
        result["web_status"] = "browser_error"
        result["web_error"] = f"{type(error).__name__}: {error}"
    return result


def normalized_time(value: str | None) -> str | None:
    """Normalize a documented source timestamp to UTC without inventing one."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def common_event(post: dict[str, Any], observation: dict[str, Any], method: str, target: str | None, query: str | None, profile: dict[str, Any] | None = None) -> dict[str, Any]:
    """Map an API post and observed counters into the shared event contract."""
    owner = post.get("owner")
    owner_id = owner.get("id") if isinstance(owner, dict) else None
    observed_metrics = {name: observation.get(name) for name in ("views", "likes", "replies", "shares", "reposts", "quotes")}
    metric_methods = observation.get("metric_methods", {})
    metrics = None
    if any(value is not None for value in observed_metrics.values()):
        raw_methods = set(metric_methods.values())
        if "threads_api_insights" in raw_methods:
            metrics_method = "official_api"
        elif method == "authenticated_profile_web" or observation.get("collection_method") == "threads_authenticated_search_web":
            metrics_method = "authenticated_web"
        else:
            metrics_method = "public_web"
        metrics = {
            "observed_at": observation["observed_at"],
            "method": metrics_method,
            "views": observed_metrics["views"],
            "likes": observed_metrics["likes"],
            "comments": observed_metrics["replies"],
            "shares": observed_metrics["shares"],
            "reposts": observed_metrics["reposts"],
            "quotes": observed_metrics["quotes"],
            "saves": None,
        }
    return {
        "schema_version": 1,
        "event_id": uuid4().hex,
        "source": "threads",
        "external_id": str(post["id"]),
        "content_type": post_type(post),
        "url": post.get("permalink"),
        "published_at": normalized_time(post.get("timestamp")),
        "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "content": {
            "title": None,
            "text": post.get("text"),
            "tags": None,
            "language": None,
            "thumbnail_url": post.get("thumbnail_url"),
            "duration_seconds": None,
        },
        "author": {
            "external_id": owner_id,
            "username": post.get("username"),
            "display_name": profile.get("name") if profile else None,
            "followers": profile.get("follower_count") if profile and type(profile.get("follower_count")) is int else None,
            "verified": profile.get("is_verified") if profile and type(profile.get("is_verified")) is bool else None,
        },
        "metrics": metrics,
        "discovery": {
            "method": method,
            "scope": "expanded" if method == "keyword_search" else "seed",
            "target": target,
            "query": query,
        },
        "source_specific": {
            "threads": {
                "media_type": post.get("media_type"),
                "quoted_post_id": observation.get("quoted_post_id"),
                "reposted_post_id": observation.get("reposted_post_id"),
                "published_at_raw": post.get("timestamp"),
                "metric_methods": metric_methods,
                "web_status": observation.get("web_status"),
                "api_insights_status": observation.get("api_insights_status"),
                "evidence_file": observation.get("evidence_file"),
            }
        },
    }


def load_seed_usernames(path: Path) -> list[str]:
    """Validate an editable JSON list of exact Threads usernames."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload or not all(isinstance(name, str) and re.fullmatch(r"@?[A-Za-z0-9_.]+", name) for name in payload):
        raise ValueError("Seed file must contain a nonempty JSON array of Threads usernames")
    return list(dict.fromkeys(name.lstrip("@").lower() for name in payload))


def session_is_ready(path: Path) -> bool:
    """Return whether a manually confirmed browser session exists locally."""
    return (path / ".authenticated").is_file()


def mark_session_ready(path: Path) -> None:
    """Mark a persistent browser profile as manually authenticated."""
    path.mkdir(parents=True, exist_ok=True)
    (path / ".authenticated").write_text("confirmed\n", encoding="utf-8")


def browser_display_args(environment: dict[str, str] | None = None) -> list[str]:
    """Select Chromium's native Wayland backend when the desktop exposes it."""
    values = environment if environment is not None else os.environ
    return ["--ozone-platform=wayland"] if values.get("WAYLAND_DISPLAY") else []


def api_only_observation(post: dict[str, Any]) -> dict[str, Any]:
    """Keep post identity and timing when public browser counters are not requested."""
    return {
        "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "quoted_post_id": (post.get("quoted_post") or {}).get("id"),
        "reposted_post_id": (post.get("reposted_post") or {}).get("id"),
        "views": None,
        "likes": None,
        "replies": None,
        "shares": None,
        "reposts": None,
        "quotes": None,
        "metric_methods": {},
        "collection_method": "threads_api",
        "web_status": "skipped",
    }


def main() -> int:
    """Collect bounded Threads sources and preserve a shared-schema file per run."""
    parser = argparse.ArgumentParser(description="Threads API plus public web engagement experiment")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--mine", action="store_true", help="Read posts owned by the authenticated Threads account")
    source.add_argument("--username", help="Exact public Threads username, without @")
    source.add_argument("--keyword", help="Keyword search; unapproved apps search only their own posts")
    source.add_argument("--seeds-file", type=Path, help="JSON array of exact public Threads usernames")
    source.add_argument("--login", action="store_true", help="Open a persistent browser for manual Threads login")
    parser.add_argument("--limit", type=int, default=5, help="Maximum API posts per source across pages")
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--include-reposts", action="store_true", help="Keep repost events as separate rows without attributing the original post's counters")
    parser.add_argument("--token-file", type=Path, default=Path(os.getenv("THREADS_TOKEN_FILE", str(Path.home() / ".config" / "social-trend-detector" / "threads_access_token"))))
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).parent / "output")
    parser.add_argument("--output", type=Path, help="Exact output path for one source")
    parser.add_argument("--headful", action="store_true")
    parser.add_argument("--skip-web", action="store_true", help="Use API posts without opening public pages")
    parser.add_argument("--public-web-fallback", action="store_true", help="Read visible public profile posts when the API denies a seed")
    parser.add_argument("--public-only", action="store_true", help="Collect public profile cards without a token or login")
    parser.add_argument("--authenticated", action="store_true", help="Collect public profiles with the saved browser session")
    parser.add_argument("--session-dir", type=Path, default=Path(__file__).parent / ".session-host", help="Persistent browser profile directory")
    parser.add_argument("--delay-seconds", type=float, default=8.0, help="Base delay between public profiles")
    parser.add_argument("--max-scrolls", type=int, default=20, help="Maximum profile-page scrolls in public collection")
    parser.add_argument("--search-sort", choices=("top", "recent"), default="top", help="Threads keyword search tab")
    arguments = parser.parse_args()
    if not 1 <= arguments.limit <= 2000:
        parser.error("--limit must be between 1 and 2000")
    if not 1 <= arguments.max_pages <= 20:
        parser.error("--max-pages must be between 1 and 20")
    if arguments.seeds_file and arguments.output:
        parser.error("--output cannot be combined with --seeds-file")
    if arguments.public_web_fallback and arguments.skip_web:
        parser.error("--public-web-fallback requires browser collection")
    if arguments.public_only and (arguments.mine or arguments.keyword or arguments.skip_web or arguments.login or arguments.authenticated):
        parser.error("--public-only requires --username or --seeds-file and browser collection")
    if arguments.authenticated and (arguments.mine or arguments.skip_web or arguments.login):
        parser.error("--authenticated requires --username, --keyword or --seeds-file and browser collection")
    if arguments.delay_seconds < 0:
        parser.error("--delay-seconds cannot be negative")
    if not 0 <= arguments.max_scrolls <= 200:
        parser.error("--max-scrolls must be between 0 and 200")
    try:
        seeds = load_seed_usernames(arguments.seeds_file) if arguments.seeds_file else []
        token = None if arguments.public_only or arguments.authenticated or arguments.login else read_token(arguments.token_file)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        return 1
    if arguments.authenticated and not session_is_ready(arguments.session_dir):
        print(f"Setup failed: no confirmed browser session in {arguments.session_dir}; run --login first", file=sys.stderr)
        return 1
    if arguments.login:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("Playwright is missing. Run uv sync first.", file=sys.stderr)
            return 2
        arguments.session_dir.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright_manager:
            context = playwright_manager.chromium.launch_persistent_context(
                str(arguments.session_dir),
                headless=False,
                args=browser_display_args(),
                locale="en-US",
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            )
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://www.threads.com/login", wait_until="domcontentloaded", timeout=25_000)
            print("Log in to Threads in the browser, then return here and press Enter.", file=sys.stderr)
            input()
            mark_session_ready(arguments.session_dir)
            context.close()
        print(json.dumps({"session": str(arguments.session_dir), "status": "confirmed"}), file=sys.stderr)
        return 0
    sources = [(True, None, None)] if arguments.mine else [(False, name, None) for name in seeds] if seeds else [(False, arguments.username, arguments.keyword)]
    if arguments.skip_web:
        page_context = None
    else:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("Playwright is missing. Run uv sync first.", file=sys.stderr)
            return 2
        page_context = sync_playwright()
    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    failures = 0
    browser = None
    context = None
    page = None
    try:
        playwright_manager = page_context.__enter__() if page_context else None
        if playwright_manager and arguments.authenticated:
            context = playwright_manager.chromium.launch_persistent_context(
                str(arguments.session_dir),
                headless=not arguments.headful,
                args=browser_display_args() if arguments.headful else [],
                locale="en-US",
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            )
        else:
            browser = playwright_manager.chromium.launch(headless=not arguments.headful) if playwright_manager else None
            context = browser.new_context(
                locale="en-US",
                user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            ) if browser else None
        page = (context.pages[0] if context.pages else context.new_page()) if context else None
        for mine, username, keyword in sources:
            label = "mine" if mine else username if username else "keyword"
            try:
                method = "keyword_search" if keyword else "target_account"
                if arguments.public_only or arguments.authenticated:
                    if page is None or (not username and not keyword):
                        raise ValueError("Browser collection requires an exact username or keyword")
                    posts = discover_public_posts(
                        page,
                        username,
                        arguments.limit,
                        arguments.max_scrolls,
                        query=keyword,
                        authenticated=arguments.authenticated,
                        search_sort=arguments.search_sort,
                    )
                    method = "keyword_search" if keyword else ("authenticated_profile_web" if arguments.authenticated else "public_profile_web")
                else:
                    try:
                        posts = discover_posts(mine, username, keyword, arguments.limit, token or "", arguments.max_pages)
                    except RuntimeError as error:
                        denied = "permission" in str(error).lower() or "dev mode" in str(error).lower()
                        if not (arguments.public_web_fallback and username and page and denied):
                            raise
                        posts = discover_public_posts(page, username, arguments.limit, arguments.max_scrolls)
                        method = "public_profile_web"
                        print(json.dumps({"source": label, "api_status": "permission_denied", "public_posts": len(posts)}, ensure_ascii=False), file=sys.stderr)
                profile = None
                if method in {"public_profile_web", "authenticated_profile_web"} and posts:
                    profile = posts[0].get("_profile")
                elif username and token:
                    try:
                        profile = lookup_profile(username, token)
                    except (OSError, ValueError, RuntimeError) as error:
                        print(json.dumps({"source": label, "profile_lookup_error": str(error)}, ensure_ascii=False), file=sys.stderr)
                if not arguments.include_reposts:
                    posts = [post for post in posts if post_type(post) != "repost"]
                timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                safe_label = re.sub(r"[^A-Za-z0-9_.-]", "_", label or "unknown")
                destination = arguments.output or arguments.output_dir / f"{timestamp}-{safe_label}.jsonl"
                destination.parent.mkdir(parents=True, exist_ok=True)
                evidence_dir = arguments.output_dir / "evidence"
                with destination.open("x", encoding="utf-8") as output:
                    for post in posts:
                        result = post.get("_observation") or (collect_page(page, post, evidence_dir) if page else api_only_observation(post))
                        if mine and post_type(post) != "repost":
                            try:
                                insights = own_post_insights(str(post["id"]), token)
                                result["api_insights_status"] = "available" if len(insights) == 6 else ("partial" if insights else "empty")
                                for metric in ("likes", "replies", "reposts", "quotes", "views", "shares"):
                                    if metric in insights:
                                        result[metric] = insights[metric]
                                        result["metric_methods"][metric] = "threads_api_insights"
                            except (OSError, ValueError, RuntimeError) as error:
                                result["api_insights_status"] = f"unavailable: {error}"
                        event_profile = post.get("_profile") if method == "keyword_search" else profile
                        event = common_event(post, result, method, username if username else (post.get("username") if mine else None), keyword, event_profile)
                        output.write(json.dumps(event, ensure_ascii=False) + "\n")
                print(json.dumps({"source": label, "posts": len(posts), "output": str(destination)}, ensure_ascii=False), file=sys.stderr)
                if (arguments.public_only or arguments.authenticated) and username != sources[-1][1] and page:
                    delay_ms = round(random.uniform(arguments.delay_seconds, arguments.delay_seconds * 1.5) * 1_000)
                    page.wait_for_timeout(delay_ms)
            except (OSError, ValueError, RuntimeError) as error:
                failures += 1
                print(json.dumps({"source": label, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
    finally:
        if context:
            context.close()
        if browser:
            browser.close()
        if page_context:
            page_context.__exit__(None, None, None)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
