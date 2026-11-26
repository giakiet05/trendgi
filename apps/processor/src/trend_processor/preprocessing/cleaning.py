"""Junk rules of preprocessing: boilerplate hashtags, replies, bot authors and low-content posts.

Rules only flag documents or remove boilerplate from the analysis text; raw observations are never
changed or deleted. Every constant here is part of the preprocessing version, so changing one
requires bumping PREPROCESSING_VERSION.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from trend_processor.preprocessing.normalize import normalize_text

# Accounts whose posts are machine-generated (Threads' Meta AI answers summarise other posts).
BOT_AUTHORS: frozenset[str] = frozenset({"threads:meta.ai"})
# Platform-wide reach hashtags that say nothing about the topic.
GENERIC_HASHTAGS: frozenset[str] = frozenset({
    "fyp", "foryou", "foryoupage", "fypシ", "xuhuong", "xuhuongtiktok", "trending", "trend", "viral", "viralvideo",
    "tiktok", "tiktoknews", "tiktokgiaitri", "tiktokviral", "capcut", "shorts", "short", "reels", "youtubeshorts",
})
# A hashtag used in at least this share of a channel's items is that channel's signature, not content.
CHANNEL_HASHTAG_SHARE = 0.5
# Signatures need enough items to be told apart from a channel covering one event repeatedly.
CHANNEL_HASHTAG_MIN_ITEMS = 5
# Fewer content words than this (hashtags count, mentions and URLs do not) carries no topic signal.
MIN_CONTENT_WORDS = 6
# Flags that keep a document out of Processing. This list only decides eligibility, never the stored
# documents, so changing it needs no version bump. short_text joined in v0.2: none of the 17 labeled
# short documents of experiments/ground-truth had a topic.
EXCLUDING_FLAGS: tuple[str, ...] = ("empty_text", "bot_author", "reply", "low_content", "short_text")

_HASHTAG = re.compile(r"(?<![\w#])#(\w+)", re.UNICODE)
_MENTION = re.compile(r"(?<![\w@])@[\w.]+", re.UNICODE)
_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+(?:\.[\w-]+)+/\S*", re.UNICODE)
_WORD = re.compile(r"\w+", re.UNICODE)
# Threads search cards start with the author's topic label (one short line) before the post body.
_THREADS_REPLY = re.compile(r"^(?:[^\n@]{1,60}\n)?@[\w.]+[ \t]*(?:\n|$)", re.UNICODE)
# Boilerplate lines of video descriptions (document v3): links, contact details and calls to subscribe.
# Only short lines are dropped, so a long content line that mentions Facebook or a website survives.
BOILERPLATE_LINE_MAX_CHARS = 160
# Subtitle cues such as "[âm nhạc]", "[vỗ tay]", "[Music]" and speaker-change markers ">>".
_TRANSCRIPT_CUE = re.compile(r"\[[^\]\n]{1,40}\]|^\s*(?:>>|-)\s*", re.MULTILINE | re.UNICODE)
_BOILERPLATE_LINE = re.compile(
    r"(?:https?://|www\.)\S+"
    r"|\b[\w-]+\.(?:com|vn|net|org|info|me|io|ly|gl|link|shop|store|tv)\b"
    r"|[\w.+-]+@[\w-]+\.[\w.]+"
    r"|(?:\+84|\b0)(?:[\s.-]?\d){8,10}\b"
    r"|\b(?:đăng\s*k[ýí]|subscribe|sub\s+kênh|nhấn\s+chuông|bấm\s+chuông|bật\s+chuông|theo\s+dõi\s+kênh|ủng\s+hộ\s+kênh"
    r"|like\s*(?:và|&|,)\s*share|follow\s+(?:kênh|fanpage|page))"
    r"|\b(?:facebook|fanpage|zalo|hotline|liên\s+hệ|instagram|telegram|tiktok)\b",
    re.IGNORECASE | re.UNICODE,
)


def channel_key(source: str, author: Mapping | None) -> str | None:
    """Return the `source:author` channel key used across the processor.

    Threads only reports a username, which then identifies the channel.

    Args:
        source: Platform.
        author: Observation `author` object.

    Returns:
        Channel key, or None when the author is unknown.
    """

    author = author or {}
    identifier = author.get("external_id") or author.get("username")
    return f"{source}:{identifier}" if identifier else None


def item_hashtags(text: str | None, tags: Iterable[str] | None) -> set[str]:
    """Return the case-folded hashtags of one observation (from text and collected tags).

    Args:
        text: Raw `content.text`.
        tags: Raw `content.tags`.

    Returns:
        Hashtags without the leading `#`.
    """

    found = {match.casefold() for match in _HASHTAG.findall(normalize_text(text or ""))}
    found.update(tag for tag in (normalize_text(t).lstrip("#").casefold() for t in tags or []) if tag)
    return found


def signature_hashtags(item_tags: Iterable[set[str]]) -> frozenset[str]:
    """Return a channel's signature hashtags from the hashtag sets of its items.

    Args:
        item_tags: One hashtag set per item of the channel.

    Returns:
        Hashtags used in at least CHANNEL_HASHTAG_SHARE of the items; empty for small channels.
    """

    sets = list(item_tags)
    if len(sets) < CHANNEL_HASHTAG_MIN_ITEMS:
        return frozenset()
    counts = Counter(tag for tags in sets for tag in tags)
    return frozenset(tag for tag, count in counts.items() if count / len(sets) >= CHANNEL_HASHTAG_SHARE)


def signatures_from_observations(observations: Mapping[str, Sequence[Mapping]]) -> dict[str, frozenset[str]]:
    """Compute channel signature hashtags from in-memory observation histories.

    Args:
        observations: Observations grouped by content item ID.

    Returns:
        Signature hashtags per channel key; channels without a signature are omitted.
    """

    tags_by_item: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for item_id, history in observations.items():
        for observation in history:
            key = channel_key(observation["source"], observation.get("author"))
            if key is None:
                continue
            content = observation.get("content") or {}
            tags_by_item[key][item_id] |= item_hashtags(content.get("text"), content.get("tags"))
    signatures = {key: signature_hashtags(items.values()) for key, items in tags_by_item.items()}
    return {key: tags for key, tags in signatures.items() if tags}


def strip_hashtags(text: str, hashtags: frozenset[str]) -> tuple[str, list[str]]:
    """Remove whole hashtags (case-insensitive) and lone `/` lines from normalized text.

    Args:
        text: Normalized text.
        hashtags: Case-folded hashtags to remove, without `#`.

    Returns:
        Cleaned text and the removed hashtags in first-seen order.
    """

    removed: list[str] = []

    def drop(match: re.Match[str]) -> str:
        tag = match.group(1).casefold()
        if tag not in hashtags:
            return match.group(0)
        if tag not in removed:
            removed.append(tag)
        return ""

    cleaned = _HASHTAG.sub(drop, text)
    # A lone "/" line is the Threads card separator between text and attachments, not content.
    lines = [line for line in cleaned.split("\n") if line.strip() != "/"]
    return normalize_text("\n".join(lines)), removed


def content_words(text: str) -> int:
    """Count words that can carry a topic: hashtags count, mentions, URLs and bare numbers do not.

    Args:
        text: Analysis text after boilerplate removal.

    Returns:
        Number of content words.
    """

    stripped = _URL.sub(" ", _MENTION.sub(" ", text)).replace("#", " ")
    return sum(1 for word in _WORD.findall(stripped) if not word.isdigit())


def is_reply(source: str, text: str) -> bool:
    """Return whether a Threads post is a reply addressed to another account.

    Replies start with the addressed `@handle` on its own line, optionally after the topic label line.
    Other platforms are excluded: TikTok captions often open by tagging collaborators.

    Args:
        source: Platform.
        text: Analysis text.

    Returns:
        True for Threads replies.
    """

    return source == "threads" and bool(_THREADS_REPLY.match(text))


@dataclass(frozen=True)
class JunkFlags:
    """Junk flags of one document.

    Attributes:
        bot_author: The author is a known bot account.
        reply: The post is a reply to another account.
        low_content: Too few content words remain.
    """

    bot_author: bool
    reply: bool
    low_content: bool


def junk_flags(source: str, channel: str | None, text: str) -> JunkFlags:
    """Evaluate the junk rules on a cleaned analysis text.

    Args:
        source: Platform.
        channel: Channel key of the latest observation.
        text: Analysis text after boilerplate removal.

    Returns:
        Junk flags; empty text is reported separately as `empty_text`.
    """

    return JunkFlags(
        bot_author=channel in BOT_AUTHORS,
        reply=is_reply(source, text),
        low_content=bool(text) and content_words(text) < MIN_CONTENT_WORDS,
    )


def drop_boilerplate_lines(text: str) -> tuple[str, int]:
    """Remove short description lines that only carry links, contacts or calls to subscribe.

    Args:
        text: Normalized description text.

    Returns:
        Text without boilerplate lines (blank-line runs collapsed) and the number of removed lines.
    """

    kept: list[str] = []
    removed = 0
    for line in text.split("\n"):
        if line.strip() and len(line) <= BOILERPLATE_LINE_MAX_CHARS and _BOILERPLATE_LINE.search(line):
            removed += 1
            continue
        if line.strip() or (kept and kept[-1].strip()):
            kept.append(line)
    return "\n".join(kept).strip("\n"), removed


def clean_transcript(text: str) -> str:
    """Remove subtitle cues and repeated lines from a normalized transcript.

    Args:
        text: Normalized transcript, one cue per line.

    Returns:
        Transcript without bracketed cues, `>>` markers, empty lines and consecutive duplicate lines.
    """

    lines: list[str] = []
    for line in _TRANSCRIPT_CUE.sub("", text).split("\n"):
        line = " ".join(line.split())
        if line and (not lines or line.casefold() != lines[-1].casefold()):
            lines.append(line)
    return "\n".join(lines)


# OCR fragments shorter than this many letters or digits are logo pieces and stray glyphs, not text.
OCR_MIN_LINE_CHARS = 3
# An OCR part shorter than this after cleaning carries no topic signal and is dropped.
OCR_MIN_CHARS = 10


def clean_ocr(text: str) -> str:
    """Drop OCR lines that are mostly noise.

    Args:
        text: OCR text, one detected region per line.

    Returns:
        Lines with at least `OCR_MIN_LINE_CHARS` letters or digits, or an empty string when what remains
        is shorter than `OCR_MIN_CHARS`.
    """

    lines = [" ".join(line.split()) for line in text.split("\n")]
    kept = [line for line in lines if sum(char.isalnum() for char in line) >= OCR_MIN_LINE_CHARS]
    cleaned = "\n".join(kept)
    return cleaned if len(cleaned) >= OCR_MIN_CHARS else ""



def ocr_lines(text: str | None) -> set[str]:
    """Return the comparable lines of an item's OCR text (whitespace collapsed, case folded).

    Args:
        text: Joined OCR text of an item's images, or None.

    Returns:
        Lines with at least `OCR_MIN_LINE_CHARS` letters or digits.
    """

    lines = (" ".join(line.split()).casefold() for line in normalize_text(text or "").split("\n"))
    return {line for line in lines if sum(char.isalnum() for char in line) >= OCR_MIN_LINE_CHARS}


def strip_signature_lines(text: str | None, signature: frozenset[str]) -> tuple[str | None, int]:
    """Remove a channel's signature OCR lines (watermarks, hotlines, page names) from an item's OCR text.

    Args:
        text: Joined OCR text of the item, or None.
        signature: Case-folded lines the channel prints on most of its images (`signature_hashtags` over
            `ocr_lines` sets uses the same share and minimum item count as hashtags).

    Returns:
        The remaining text (None when nothing is left) and the number of removed lines.
    """

    if not text or not signature:
        return text, 0
    kept = [line for line in text.split("\n") if " ".join(normalize_text(line).split()).casefold() not in signature]
    removed = len(text.split("\n")) - len(kept)
    return ("\n".join(kept) or None), removed
