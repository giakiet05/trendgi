"""Discover public Facebook permalinks for a keyword through DuckDuckGo's HTML results.

Facebook's own search is unavailable to logged-out visitors (HTTP 404) or throttled per IP, so the
scraper asks a web search engine for ``site:facebook.com <query>`` with a recency filter and then
opens each permalink on Facebook. Only single-post permalinks are kept; Pages, profiles, photos and
reels (a carousel of many reels) are dropped.
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from facebook_scraper.parser import is_facebook_url

SEARCH_HOST = "html.duckduckgo.com"
BLOCK_MARKERS = ("anomaly-modal", "unfortunately, bots use duckduckgo too", "please complete the following challenge",
                 "if this persists, please")


@dataclass(frozen=True, slots=True)
class Permalink:
    """Identify one discovered Facebook post.

    @param url: Canonical HTTPS URL to open.
    @param key: Stable deduplication key.
    @param post_id: Numeric post ID when the URL carries it, else None (``pfbid`` links).
    """

    url: str
    key: str
    post_id: str | None


def search_url(query: str, freshness: str, region: str) -> str:
    """Build the DuckDuckGo HTML results URL for a Facebook-only query.

    @param query: Normalized search phrase.
    @param freshness: ``d`` (day), ``w`` (week), ``m`` (month) or empty for any time.
    @param region: DuckDuckGo region such as ``vn-vi``; empty for none.
    @returns: Absolute HTTPS URL.
    """

    params = {"q": f"site:facebook.com {query}"}
    if freshness:
        params["df"] = freshness
    if region:
        params["kl"] = region
    return f"https://{SEARCH_HOST}/html/?{urlencode(params, quote_via=quote)}"


def is_search_url(url: str) -> bool:
    """Accept only the DuckDuckGo HTML endpoint over HTTPS.

    @param url: Candidate URL.
    @returns: True when the URL points at ``https://html.duckduckgo.com``.
    """

    try:
        parsed = urlsplit(url)
        return parsed.scheme == "https" and parsed.hostname == SEARCH_HOST and parsed.port in (None, 443) and not parsed.username
    except ValueError:
        return False


def unwrap(href: str) -> str:
    """Resolve DuckDuckGo's ``/l/?uddg=<target>`` redirect wrapper.

    @param href: Result anchor href.
    @returns: The wrapped target URL, or the href itself.
    """

    target = parse_qs(urlsplit(href).query).get("uddg")
    return unquote(target[0]) if target else href


def normalize_permalink(url: str) -> Permalink | None:
    """Map a Facebook URL to a single-post permalink, or None for anything else.

    @param url: Facebook URL from a search result.
    @returns: Canonical permalink or None for Pages, profiles, photos, reels and foreign hosts.
    """

    if not is_facebook_url(url):
        return None
    parsed = urlsplit(url)
    path = re.sub(r"/{2,}", "/", parsed.path)
    base = "https://www.facebook.com"
    if match := re.fullmatch(r"/groups/([A-Za-z0-9.]+)/(?:permalink|posts)/(\d+)/?", path):
        return Permalink(f"{base}/groups/{match[1]}/posts/{match[2]}/", f"group:{match[1]}:{match[2]}", match[2])
    if match := re.fullmatch(r"/([A-Za-z0-9.]+)/posts/(?:[^/]+/)?(\d+)/?", path):
        return Permalink(f"{base}/{match[1]}/posts/{match[2]}/", f"post:{match[2]}", match[2])
    if match := re.fullmatch(r"/([A-Za-z0-9.]+)/posts/(pfbid[A-Za-z0-9]+)/?", path):
        return Permalink(f"{base}/{match[1]}/posts/{match[2]}/", f"pfbid:{match[2]}", None)
    if match := re.fullmatch(r"/([A-Za-z0-9.]+)/videos/(?:[^/]+/)?(\d+)/?", path):
        return Permalink(f"{base}/{match[1]}/videos/{match[2]}/", f"video:{match[2]}", None)
    if path in {"/permalink.php", "/story.php"}:
        query = parse_qs(parsed.query)
        story, owner = query.get("story_fbid", [""])[0], query.get("id", [""])[0]
        if re.fullmatch(r"\d+|pfbid[A-Za-z0-9]+", story) and re.fullmatch(r"\d+", owner):
            return Permalink(f"{base}/permalink.php?story_fbid={story}&id={owner}", f"story:{owner}:{story}",
                             story if story.isdecimal() else None)
    return None


def permalinks_from_hrefs(hrefs: list[str]) -> list[Permalink]:
    """Return unique post permalinks from result anchors, preserving result order.

    @param hrefs: Anchor hrefs of one or more result pages.
    @returns: Deduplicated permalinks.
    """

    found: dict[str, Permalink] = {}
    for href in hrefs:
        permalink = normalize_permalink(unwrap(href))
        if permalink is not None:
            found.setdefault(permalink.key, permalink)
    return list(found.values())


def is_blocked(html: str) -> bool:
    """Tell whether DuckDuckGo answered with its bot challenge instead of results.

    @param html: Result page HTML.
    @returns: True when a known challenge marker is present.
    """

    lowered = html.lower()
    return any(marker in lowered for marker in BLOCK_MARKERS)
