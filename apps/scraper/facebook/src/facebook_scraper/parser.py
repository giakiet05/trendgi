"""Map Facebook Story nodes from server-rendered JSON and GraphQL responses to raw events.

Logged-out Facebook pages embed their data in ``<script type="application/json">`` blocks and load
more through ``/api/graphql/`` responses made of newline-separated JSON objects. Both carry the same
``Story`` node shape (``post_id``, ``creation_time``, ``comet_sections``, ``actors``), so one parser
serves Page timelines and single-post permalinks. Unobserved values stay null; nothing is guessed.
"""

import hashlib
import json
import re
from datetime import datetime, timezone
from html import unescape
from typing import Iterator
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

_SSR_JSON = re.compile(r'<script type="application/json"[^>]*>(.*?)</script>', re.S)
_HASHTAG = re.compile(r"#(\w+)", re.UNICODE)
_FACEBOOK_HOSTS = {"www.facebook.com", "facebook.com", "m.facebook.com", "web.facebook.com"}
# Facebook prefixes some JSON responses with an infinite loop to defeat JSON hijacking.
_JSON_GUARD = "for (;;);"


def utc_now() -> str:
    """Return an explicit UTC instant for a source observation.

    @returns: ISO-8601 timestamp with a ``Z`` suffix.
    """

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_graphql_body(text: str) -> list[object]:
    """Decode every JSON object of a GraphQL response body, skipping undecodable lines.

    @param text: Raw response body; one JSON object per line, optionally guard-prefixed.
    @returns: Decoded objects in response order (possibly empty).
    """

    objects = []
    for line in text.removeprefix(_JSON_GUARD).splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            objects.append(json.loads(line))
        except ValueError:
            continue
    return objects


def extract_ssr_json(html: str) -> list[object]:
    """Decode the server-rendered JSON blocks of a Facebook HTML document.

    @param html: Full page HTML.
    @returns: Decoded blocks; undecodable blocks are skipped.
    """

    objects = []
    for block in _SSR_JSON.findall(html):
        try:
            objects.append(json.loads(unescape(block) if block.lstrip().startswith("&") else block))
        except ValueError:
            continue
    return objects


def _children(value: object) -> Iterator[object]:
    """Yield the direct container children of a JSON value."""

    if isinstance(value, dict):
        yield from value.values()
    elif isinstance(value, list):
        yield from value


def _is_story(value: object) -> bool:
    """Tell whether a JSON value is a Story node with a numeric post identity."""

    return (isinstance(value, dict) and value.get("__typename") == "Story"
            and isinstance(value.get("post_id"), str) and value["post_id"].isdecimal())


def find_stories(objects: list[object]) -> list[dict]:
    """Return top-level Story nodes, one per post, keeping the richest copy of each.

    Nested stories (a shared post's original, a comment's story) are not collected separately:
    traversal stops at the first Story on each branch.

    @param objects: Decoded SSR blocks or GraphQL objects.
    @returns: Stories in first-seen order, deduplicated by ``post_id``.
    """

    best: dict[str, tuple[int, dict]] = {}
    order: list[str] = []
    stack = list(reversed(objects))
    while stack:
        value = stack.pop()
        if _is_story(value):
            size = len(json.dumps(value, ensure_ascii=False))
            post_id = value["post_id"]
            if post_id not in best:
                order.append(post_id)
                best[post_id] = (size, value)
            elif size > best[post_id][0]:
                best[post_id] = (size, value)
            continue
        stack.extend(reversed(list(_children(value))))
    return [best[post_id][1] for post_id in order]


def _first(value: object, key: str) -> object:
    """Return the first non-null value stored under ``key`` anywhere below a JSON value."""

    for node in _walk(value):
        if node.get(key) is not None:
            return node[key]
    return None


def video_page_story(objects: list[object], video_id: str) -> dict | None:
    """Assemble a Story-shaped node from a logged-out ``/<page>/videos/<id>`` watch page.

    Watch pages do not render the post as a ``Story`` with ``post_id``. The post lives in the
    ``creation_story`` of the Video media whose ``id`` is the URL's video ID, and its counters in a
    separate feedback object (the only one with a ``video_view_count_renderer``). The returned node
    uses the same paths as timeline stories so ``story_event`` maps it unchanged.

    @param objects: Decoded SSR blocks of the watch page.
    @param video_id: Numeric video ID from the permalink.
    @returns: A synthetic Story node, or None when the video's post is not exposed.
    """

    media = next((node for value in objects for node in _walk(value)
                  if node.get("__typename") == "Video" and node.get("id") == video_id and isinstance(node.get("creation_story"), dict)), None)
    if media is None:
        return None
    creation = media["creation_story"]
    post_id, created = _first(creation, "post_id"), _first(creation, "creation_time")
    if not isinstance(post_id, str) or not post_id.isdecimal():
        return None
    owner = media.get("owner") if isinstance(media.get("owner"), dict) else {}
    # The player copy of the same Video node carries the poster frame; the metadata copy does not.
    poster = next((node["preferred_thumbnail"] for value in objects for node in _walk(value)
                   if node.get("__typename") == "Video" and node.get("id") == video_id and isinstance(node.get("preferred_thumbnail"), dict)), None)
    message = _first(_get(creation, "comet_sections", "message"), "message")
    feedback = next((node for value in objects for node in _walk(value) if "video_view_count_renderer" in node), {})
    plays = _get(feedback, "video_view_count_renderer", "feedback", "play_count")
    summary = {"reaction_count": feedback.get("reaction_count"), "share_count": feedback.get("share_count"),
               "comment_rendering_instance": feedback.get("comment_rendering_instance"),
               "video_view_count": int(plays) if isinstance(plays, str) and plays.isdecimal() else plays}
    return {
        "__typename": "Story", "post_id": post_id, "creation_time": created,
        "actors": [{"__typename": owner.get("__typename"), "id": owner.get("id"), "name": owner.get("name")}],
        "attachments": [{"media": {"__typename": "Video", "id": video_id, "preferred_thumbnail": poster}}],
        "comet_sections": {
            "content": {"story": {"message": message if isinstance(message, dict) else None}},
            # The header carries delegate_page / verified badge data used to classify the author.
            "context_layout": creation.get("comet_sections"),
            "feedback": {"story": {"comet_ufi_summary_and_actions_renderer": {"feedback": summary}}},
        },
    }


def _walk(value: object) -> Iterator[dict]:
    """Yield every dictionary below a JSON value, depth first in document order."""

    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            yield current
        # Reversed so the stack pops children in document order (album photos keep their order).
        stack.extend(reversed(list(_children(current))))


def _get(value: object, *path: str | int) -> object:
    """Follow a key/index path, returning None when any step is missing."""

    for step in path:
        if isinstance(step, int) and isinstance(value, list) and -len(value) <= step < len(value):
            value = value[step]
        elif isinstance(step, str) and isinstance(value, dict):
            value = value.get(step)
        else:
            return None
    return value


def _count(value: object) -> int | None:
    """Keep observed nonnegative integer counts, including zero."""

    return value if type(value) is int and value >= 0 else None


def _summary_feedback(story: dict) -> dict | None:
    """Return the post's own reaction/comment/share summary, never a comment's feedback.

    Facebook renders the post's counters in ``comet_ufi_summary_and_actions_renderer.feedback``;
    comments carry their own feedback objects deeper in the tree, so a generic search could pick
    a comment's reaction count instead of the post's.
    """

    for node in _walk(_get(story, "comet_sections", "feedback")):
        feedback = _get(node, "comet_ufi_summary_and_actions_renderer", "feedback")
        if isinstance(feedback, dict):
            return feedback
    return None


def _metrics(story: dict) -> dict[str, int | None]:
    """Return the observed counters of a post; unobserved counters stay None."""

    feedback = _summary_feedback(story)
    # Logged out the counters sit on the summary feedback; signed in (the "modern" renderer) each action
    # button (react, comment, share) carries its own feedback with the counter, so both are searched.
    sources = [feedback, *(_get(renderer, "feedback") for renderer in (_get(feedback, "adaptive_ufi_action_renderers") or []))]

    def first(*path: str) -> int | None:
        """Return the first observed counter along ``path`` among the feedback sources."""

        return next((value for source in sources if (value := _count(_get(source, *path))) is not None), None)

    return {"views": first("video_view_count"), "likes": first("reaction_count", "count"),
            "comments": first("comment_rendering_instance", "comments", "total_count"),
            "shares": first("share_count", "count"), "reposts": None, "quotes": None, "saves": None}


def _message(story: dict) -> str | None:
    """Return the post's own message text, never a comment or a nested story's text."""

    content = _get(story, "comet_sections", "content", "story")
    for candidate in (_get(content, "message", "text"), _get(content, "comet_sections", "message", "story", "message", "text"),
                      _get(story, "message", "text")):
        if isinstance(candidate, str) and candidate.strip():
            return candidate
    return None


def _attachment_title(story: dict) -> str | None:
    """Return the title of a shared link or media attachment when Facebook exposes one."""

    for attachment in _get(story, "attachments") or []:
        for node in _walk(attachment):
            title = _get(node, "title_with_entities", "text")
            if isinstance(title, str) and title.strip():
                return title
    return None


def _is_video(story: dict) -> bool:
    """Tell whether any attachment of the story is a video."""

    return any(node.get("__typename") == "Video" for attachment in _get(story, "attachments") or []
               for node in _walk(attachment))


# Preferred image fields of one media node, largest first. Photos expose viewer_image (full size) and
# image (feed size); videos expose image as their poster frame; link previews use large_share_image.
_PHOTO_KEYS = ("viewer_image", "photo_image", "image")
_VIDEO_KEYS = ("preferred_thumbnail", "image")
_SHARE_KEYS = ("large_share_image", "image")


def _uri(node: object, keys: tuple[str, ...]) -> str | None:
    """Return the first HTTPS image URI stored under ``key.uri`` (or ``key.image.uri``)."""

    for key in keys:
        value = _get(node, key)
        uri = _get(value, "uri") or _get(value, "image", "uri")
        if isinstance(uri, str) and uri.startswith("https://"):
            return uri
    return None


def media_of(story: dict) -> tuple[list[dict], str | None, str]:
    """Collect the images a post shows, in display order.

    Photos (single or album) become ``attachment`` references; a video's poster frame and a link
    preview become ``thumbnail`` references. A text-only post has no media (``[]``, COMPLETE): its
    coloured background is decoration, not content, and is ignored. An album whose declared size
    exceeds the photos Facebook rendered is PARTIAL.

    @param story: Story node.
    @returns: ``(references, thumbnail_url, completeness)``.
    """

    seen: dict[str, tuple[str, str]] = {}
    expected = 0
    for attachment in _get(story, "attachments") or []:
        declared = _count(_get(attachment, "styles", "attachment", "all_subattachments", "count"))
        found_here = 0
        for node in _walk(attachment):
            media = node.get("media") if isinstance(node.get("media"), dict) else None
            if media is None:
                continue
            kind = media.get("__typename")
            if kind == "Photo":
                uri, role = _uri(media, _PHOTO_KEYS), "attachment"
            elif kind == "Video":
                uri, role = _uri(media, _VIDEO_KEYS), "thumbnail"
            else:
                uri, role = _uri(media, _SHARE_KEYS), "thumbnail"
            if uri is None:
                continue
            identity = media.get("id") if isinstance(media.get("id"), str) else uri
            if identity not in seen:
                seen[identity] = (uri, role)
                found_here += 1
        expected += max(declared or 0, found_here)
    positions = {"attachment": 0, "thumbnail": 0}
    references = []
    for uri, role in seen.values():
        references.append(image_reference(uri, role=role, position=positions[role]))
        positions[role] += 1
    thumbnail = next((reference["original_url"] for reference in references if reference["role"] == "thumbnail"), None)
    return references, thumbnail, "PARTIAL" if expected > len(references) else "COMPLETE"


def _post_url(story: dict, fallback: str | None) -> str | None:
    """Return the story's canonical public Facebook URL, else the visited permalink."""

    content = _get(story, "comet_sections", "content", "story")
    for candidate in (_get(story, "permalink_url"), _get(content, "wwwURL"), _get(story, "url"), fallback):
        if isinstance(candidate, str) and is_facebook_url(candidate):
            return candidate
    return None


def is_facebook_url(url: str) -> bool:
    """Accept only credential-free HTTPS URLs on Facebook's public web hosts.

    @param url: Candidate URL.
    @returns: True for ``https://(www.|m.|web.)facebook.com/...`` without credentials or port.
    """

    try:
        parsed = urlsplit(url)
        return (parsed.scheme == "https" and parsed.hostname in _FACEBOOK_HOSTS and parsed.port in (None, 443)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def _group(story: dict) -> dict[str, str] | None:
    """Return the public group a story was posted in, if any."""

    target = _get(story, "to")
    if isinstance(target, dict) and target.get("__typename") == "Group" and isinstance(target.get("id"), str):
        name = target.get("name")
        return {"id": target["id"], "name": name.strip() if isinstance(name, str) else None}
    return None


def _vanity(url: object) -> str | None:
    """Return the lowercase vanity name of a profile URL, or None for numeric profile links."""

    if not isinstance(url, str) or not is_facebook_url(url):
        return None
    match = re.fullmatch(r"/([A-Za-z0-9.]{2,100})/?", urlsplit(url).path)
    return match[1].lower() if match and match[1].lower() not in {"profile.php", "people"} else None


def pseudonym(actor_id: str, salt: str) -> str:
    """Return a stable one-way pseudonym for a personal account identifier.

    @param actor_id: Facebook numeric account ID.
    @param salt: Deployment-specific salt so pseudonyms cannot be matched across datasets.
    @returns: ``anon:<24 hex chars>``.
    """

    return "anon:" + hashlib.sha256(f"{salt}:{actor_id}".encode()).hexdigest()[:24]


def _author(story: dict, *, public: bool, salt: str) -> dict:
    """Map the posting actor, keeping identity only for Pages (public organisations).

    Personal accounts (no ``delegate_page``) keep only a salted pseudonym so the processor can still
    count distinct authors without storing who they are.
    """

    actor = _get(story, "actors", 0) or _get(story, "comet_sections", "content", "story", "actors", 0)
    actor = actor if isinstance(actor, dict) else {}
    actor_id = actor.get("id") if isinstance(actor.get("id"), str) and actor["id"].isdecimal() else None
    # The header (context_layout) describes the poster; comments elsewhere describe other people.
    header = _get(story, "comet_sections", "context_layout")
    is_page = public or any(node.get("id") == actor_id and node.get("delegate_page") for node in _walk(header)) if actor_id else public
    verified = True if any("VerifiedBadge" in str(node.get("__typename", "")) for node in _walk(header)) else None
    if is_page:
        name = actor.get("name")
        return {"external_id": actor_id, "username": _vanity(actor.get("url") or actor.get("profile_url")),
                "display_name": name.strip() if isinstance(name, str) and name.strip() else None,
                "followers": None, "verified": verified}
    return {"external_id": pseudonym(actor_id, salt) if actor_id else None, "username": None, "display_name": None,
            "followers": None, "verified": None}


def published_at(story: dict) -> str | None:
    """Return the story's creation instant as ISO UTC, or None when unobserved.

    @param story: Story node.
    @returns: ISO timestamp or None.
    """

    created = _count(story.get("creation_time"))
    if created is None:
        return None
    try:
        return datetime.fromtimestamp(created, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def story_event(story: dict, observed_at: str, rank: int, *, salt: str, seed: str | None = None,
                query: str | None = None, fallback_url: str | None = None, surface: str | None = None,
                public_author: bool | None = None) -> RawPostEvent:
    """Map one Story node to a raw post observation.

    @param story: Top-level Story node.
    @param observed_at: Collection instant (ISO UTC).
    @param rank: 1-based position within the target's results.
    @param salt: Salt for personal-author pseudonyms.
    @param seed: Seed key when collected from a seed feed (Page name or `groups/<id>`).
    @param query: Search phrase when discovered by keyword.
    @param fallback_url: Visited permalink used when the story exposes no URL.
    @param surface: Collection surface; defaults to ``page_timeline`` for seeds and ``permalink`` for queries.
    @param public_author: Keep the poster's identity as a Page; defaults to True for seeds (Page timelines)
        and False for queries. Group feeds pass False: their posters are people.
    @returns: A raw event; callers validate it against the contract.
    @raises ValueError: When the story has no usable identity or URL.
    """

    if not _is_story(story):
        raise ValueError("Facebook story has no numeric post ID")
    if (seed is None) == (query is None):
        raise ValueError("Facebook story must come from exactly one seed or query")
    url = _post_url(story, fallback_url)
    if url is None:
        raise ValueError("Facebook story has no public URL")
    text = _message(story)
    title = _attachment_title(story)
    tags = list(dict.fromkeys(_HASHTAG.findall(text))) if text else []
    counts = _metrics(story)
    media, thumbnail, completeness = media_of(story)
    metrics = ({"observed_at": observed_at, "method": MetricMethod.PUBLIC_WEB, **counts}
               if any(value is not None for value in counts.values()) else None)
    group = _group(story)
    surface = surface or ("page_timeline" if seed is not None else "permalink")
    specific: dict[str, object] = {"surface": surface, "result_rank": rank}
    if query is not None:
        specific["discovered_via"] = "facebook_search" if surface == "facebook_search" else "duckduckgo"
    if group is not None:
        specific["group"] = group
    return RawPostEvent(
        schema_version=RAW_POST_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.FACEBOOK,
        external_id=story["post_id"], content_type=ContentType.VIDEO if _is_video(story) else ContentType.POST,
        url=url, published_at=published_at(story), collected_at=observed_at,
        content={"title": title, "text": text, "tags": tags or None, "language": None, "thumbnail_url": thumbnail,
                 "duration_seconds": None, "media": media, "media_completeness": completeness},
        author=_author(story, public=(seed is not None) if public_author is None else public_author, salt=salt),
        metrics=metrics,
        discovery={"method": DiscoveryMethod.TARGET_ACCOUNT if seed is not None else DiscoveryMethod.KEYWORD_SEARCH,
                   "scope": DiscoveryScope.SEED if seed is not None else DiscoveryScope.EXPANDED,
                   "target": seed, "query": query},
        source_specific={"facebook": specific},
    )
