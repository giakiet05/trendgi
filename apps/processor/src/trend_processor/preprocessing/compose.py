"""Compose title, text, transcript and tags into one analysis text."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType

from trend_processor.preprocessing.cleaning import (
    clean_ocr,
    clean_transcript,
    drop_boilerplate_lines,
    strip_hashtags,
)
from trend_processor.preprocessing.normalize import normalize_text

# Bump PREPROCESSING_VERSION whenever any rule in this package changes output text.
# v3 since v0.2.0: with transcripts it raised recall to 0.916 and ARI to 0.841 on the labeled set
# (experiments/ground-truth/README.md). Processing selects documents of this version only, so a
# database built with v2 needs a REPROCESS before EVALUATE finds documents.
# Exception (v0.9.31): signature hashtags now come from a channel's newest posts instead of its whole history. That
# changed 0.32% of documents (experiments/channel-hashtag-limit), so the version stayed and stored documents were kept.
PREPROCESSING_VERSION = "v3"
SHORT_TEXT_CHARS = 24
# Parts parsed as HTML; empty by default because no source is confirmed to send markup.
HTML_TEXT_PARTS: frozenset[str] = frozenset()
# A part cut below this many characters is dropped instead of kept as a fragment.
MIN_PART_CHARS = 20


@dataclass(frozen=True)
class ComposeOptions:
    """Composition rules of one document version.

    Attributes:
        drop_boilerplate: Drop link/contact/subscribe lines from YouTube descriptions.
        include_transcript: Include a successful transcript as a part.
        include_ocr: Include text read from the item's images as a part.
        clean_transcript: Remove subtitle cues and repeated lines from the transcript.
        part_chars: Character cap per part (`title`, `text`, `transcript`, `tags`); absent means no cap.
        total_chars: Character budget of the whole text, filled in part order; None means no budget.
    """

    drop_boilerplate: bool = False
    include_transcript: bool = True
    include_ocr: bool = False
    clean_transcript: bool = False
    part_chars: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))
    total_chars: int | None = None


# e5 reads 512 tokens and the instruction prompt takes 21 of them. On 3,000 v2 documents the
# tokenizer averaged 3.6 characters per token (p10 2.9), so 1,450 characters stay under the limit
# for nearly every document; only YouTube descriptions exceeded it before (20.7% of them).
V3_PART_CHARS = MappingProxyType({"title": 300, "text": 1000, "transcript": 600, "ocr": 400, "tags": 200})
V3_TOTAL_CHARS = 1450
VERSION_OPTIONS: Mapping[str, ComposeOptions] = MappingProxyType({
    "v2": ComposeOptions(),
    "v3": ComposeOptions(drop_boilerplate=True, include_ocr=True, clean_transcript=True, part_chars=V3_PART_CHARS,
                         total_chars=V3_TOTAL_CHARS),
})
# Experiment-only variants built by `trend-processor lab build`; never selected by the worker.
VERSION_OPTIONS = MappingProxyType({
    **VERSION_OPTIONS,
    "v3-notx": replace(VERSION_OPTIONS["v3"], include_transcript=False),
    "v3-noocr": replace(VERSION_OPTIONS["v3"], include_ocr=False),
    "v3-nobudget": replace(VERSION_OPTIONS["v3"], part_chars=MappingProxyType({}), total_chars=None),
})


def options_for(version: str) -> ComposeOptions:
    """Return the composition rules of a document version.

    Args:
        version: Document version, e.g. `v2`, `v3`.

    Returns:
        Composition options.

    Raises:
        ValueError: The version is unknown.
    """

    try:
        return VERSION_OPTIONS[version]
    except KeyError:
        raise ValueError(f"unknown document version {version!r}; known: {', '.join(VERSION_OPTIONS)}") from None


@dataclass(frozen=True)
class TextPart:
    """One contributed part and the observation it came from.

    Attributes:
        part: `title`, `text`, `transcript` or `tags`.
        observation_id: Event ID of the source observation.
        chars: Characters of the part in the analysis text.
        truncated: Whether the part was cut to fit its cap or the total budget.
    """

    part: str
    observation_id: str
    chars: int = 0
    truncated: bool = False


@dataclass(frozen=True)
class ComposedText:
    """Normalized analysis text with provenance of each included part.

    Attributes:
        text: Parts joined by newlines; empty when nothing usable exists.
        parts: Included parts in output order.
        removed_hashtags: Boilerplate hashtags removed from the text, without `#`.
        removed_lines: Boilerplate description lines removed.
    """

    text: str
    parts: tuple[TextPart, ...]
    removed_hashtags: tuple[str, ...] = ()
    removed_lines: int = 0


def compose_text(
    *,
    title: str | None,
    body: str | None,
    tags: list[str] | None,
    observation_id: str,
    transcript: str | None = None,
    transcript_observation_id: str | None = None,
    drop_hashtags: frozenset[str] = frozenset(),
    source: str | None = None,
    options: ComposeOptions = VERSION_OPTIONS["v2"],
    ocr: str | None = None,
) -> ComposedText:
    """Join normalized parts in the order title, text, transcript, OCR, tags.

    Identical normalized parts are kept once. Tags are appended as hashtags
    only when the hashtag is not already present in the composed text.
    Boilerplate hashtags and lone `/` separator lines are removed from every part.
    With document-v3 options, YouTube description boilerplate lines are dropped and every part is
    cut to its cap and to what remains of the total budget, at a word boundary.

    Args:
        title: Raw `content.title`.
        body: Raw `content.text`.
        tags: Raw `content.tags`.
        observation_id: Observation providing title, text and tags.
        transcript: Successful transcript text, possibly from an older observation.
        transcript_observation_id: Observation providing the transcript.
        drop_hashtags: Case-folded boilerplate hashtags (without `#`) to remove.
        source: Platform of the observation; boilerplate removal applies to YouTube only.
        options: Composition rules of the document version.
        ocr: Text read from the item's images (of the latest observation), when OCR ran.

    Returns:
        Composed text and its part provenance.
    """

    normalized_parts: list[str] = []
    texts: list[str] = []
    parts: list[TextPart] = []
    removed: list[str] = []
    removed_lines = 0
    remaining = options.total_chars
    candidates = (
        ("title", title, observation_id),
        ("text", body, observation_id),
        ("transcript", transcript if options.include_transcript else None, transcript_observation_id or observation_id),
        ("ocr", ocr if options.include_ocr else None, observation_id),
    )
    for name, value, source_id in candidates:
        if not value:
            continue
        normalized, dropped = strip_hashtags(normalize_text(value, is_html=name in HTML_TEXT_PARTS), drop_hashtags)
        removed.extend(tag for tag in dropped if tag not in removed)
        if options.clean_transcript and name == "transcript":
            normalized = clean_transcript(normalized)
        if name == "ocr":
            normalized = clean_ocr(normalized)
        if options.drop_boilerplate and name == "text" and source == "youtube":
            normalized, lines = drop_boilerplate_lines(normalized)
            removed_lines += lines
        if not normalized or normalized in normalized_parts:
            continue
        normalized_parts.append(normalized)
        piece, truncated = _fit(normalized, options.part_chars.get(name), remaining)
        if piece:
            texts.append(piece)
            parts.append(TextPart(name, source_id, len(piece), truncated))
            remaining = None if remaining is None else remaining - len(piece) - 1
    hashtags = _missing_hashtags(tags or [], "\n".join(normalized_parts))
    removed.extend(tag[1:].casefold() for tag in hashtags if tag[1:].casefold() in drop_hashtags and tag[1:].casefold() not in removed)
    hashtags = [tag for tag in hashtags if tag[1:].casefold() not in drop_hashtags]
    if hashtags:
        piece, truncated = _fit(" ".join(hashtags), options.part_chars.get("tags"), remaining)
        if piece:
            texts.append(piece)
            parts.append(TextPart("tags", observation_id, len(piece), truncated))
    return ComposedText("\n".join(texts), tuple(parts), tuple(removed), removed_lines)


def _fit(text: str, cap: int | None, remaining: int | None) -> tuple[str, bool]:
    """Cut text to its cap and the remaining budget at a word boundary.

    Args:
        text: Normalized part text.
        cap: Character cap of the part, or None.
        remaining: Characters left in the total budget, or None.

    Returns:
        The kept text (empty when too little room remains) and whether it was cut.
    """

    limits = [limit for limit in (cap, remaining) if limit is not None]
    if not limits or len(text) <= min(limits):
        return text, False
    limit = min(limits)
    if limit < MIN_PART_CHARS:
        return "", True
    cut = text[:limit]
    boundary = max(cut.rfind(" "), cut.rfind("\n"))
    # Keep a partial word only when the last boundary is too far back to be worth it.
    if boundary >= limit * 0.7:
        cut = cut[:boundary]
    return cut.rstrip(), True


def _missing_hashtags(tags: list[str], existing: str) -> list[str]:
    """Return observed tags as hashtags that do not already appear as whole hashtags."""

    lowered = existing.casefold()
    missing: list[str] = []
    for tag in tags:
        tag = normalize_text(tag).lstrip("#")
        if not tag:
            continue
        hashtag = "#" + tag
        # Whole-hashtag match so "#vang" does not count as present inside "#vangbac".
        present = re.search(r"(?<!\w)" + re.escape(hashtag.casefold()) + r"(?!\w)", lowered)
        if not present and hashtag not in missing:
            missing.append(hashtag)
    return missing


@dataclass(frozen=True)
class CleanParts:
    """Every content part of a document, cleaned by the v3 rules but neither deduplicated nor cut (ADR-0035).

    Processing joins them with a compose recipe (`compose_parts`). Cleaning is fixed here, so a recipe only
    chooses parts and caps; the default recipe reproduces `analysis_text` of document v3 character for character.

    Attributes:
        title: Cleaned title, or None.
        text: Cleaned body (YouTube boilerplate lines dropped), or None.
        transcript: Cleaned transcript (subtitle cues and repeated lines removed), or None.
        ocr: Cleaned OCR text, or None.
        hashtags: Observed tags as hashtags in order, without duplicates and boilerplate tags.
        sources: Observation ID of each part (`tags` included).
        removed_hashtags: Boilerplate hashtags removed from any part, without `#`.
        removed_lines: Boilerplate description lines removed.
    """

    title: str | None = None
    text: str | None = None
    transcript: str | None = None
    ocr: str | None = None
    hashtags: tuple[str, ...] = ()
    sources: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    removed_hashtags: tuple[str, ...] = ()
    removed_lines: int = 0

    def get(self, name: str) -> str | None:
        """Return a text part by name (`tags` is joined by spaces)."""

        if name == "tags":
            return " ".join(self.hashtags) or None
        return getattr(self, name)

    def to_document(self) -> dict:
        """Return the stored shape (`item_documents.parts`)."""

        return {"title": self.title, "text": self.text, "transcript": self.transcript, "ocr": self.ocr,
                "hashtags": list(self.hashtags), "sources": dict(self.sources)}

    @classmethod
    def from_document(cls, data: Mapping[str, object]) -> CleanParts:
        """Rebuild parts from `item_documents.parts`."""

        return cls(title=data.get("title"), text=data.get("text"), transcript=data.get("transcript"), ocr=data.get("ocr"),
                   hashtags=tuple(data.get("hashtags") or ()), sources=MappingProxyType(dict(data.get("sources") or {})))


def clean_parts(
    *,
    title: str | None,
    body: str | None,
    tags: list[str] | None,
    observation_id: str,
    transcript: str | None = None,
    transcript_observation_id: str | None = None,
    drop_hashtags: frozenset[str] = frozenset(),
    source: str | None = None,
    ocr: str | None = None,
) -> CleanParts:
    """Clean every part with the v3 rules and keep them apart.

    Args:
        title: Raw `content.title`.
        body: Raw `content.text`.
        tags: Raw `content.tags`.
        observation_id: Observation providing title, text and tags.
        transcript: Successful transcript text, possibly from an older observation.
        transcript_observation_id: Observation providing the transcript.
        drop_hashtags: Case-folded boilerplate hashtags (without `#`) to remove.
        source: Platform of the observation; boilerplate removal applies to YouTube only.
        ocr: Text read from the item's images, when OCR ran.

    Returns:
        Cleaned parts with their provenance.
    """

    options = VERSION_OPTIONS["v3"]
    values: dict[str, str | None] = {}
    sources: dict[str, str] = {}
    removed: list[str] = []
    removed_lines = 0
    for name, value, source_id in (("title", title, observation_id), ("text", body, observation_id),
                                   ("transcript", transcript, transcript_observation_id or observation_id),
                                   ("ocr", ocr, observation_id)):
        if not value:
            continue
        normalized, dropped = strip_hashtags(normalize_text(value, is_html=name in HTML_TEXT_PARTS), drop_hashtags)
        removed.extend(tag for tag in dropped if tag not in removed)
        if options.clean_transcript and name == "transcript":
            normalized = clean_transcript(normalized)
        if name == "ocr":
            normalized = clean_ocr(normalized)
        if options.drop_boilerplate and name == "text" and source == "youtube":
            normalized, lines = drop_boilerplate_lines(normalized)
            removed_lines += lines
        if normalized:
            values[name], sources[name] = normalized, source_id
    hashtags: list[str] = []
    for tag in tags or []:
        tag = normalize_text(tag).lstrip("#")
        if not tag:
            continue
        if tag.casefold() in drop_hashtags:
            if tag.casefold() not in removed:
                removed.append(tag.casefold())
            continue
        if "#" + tag not in hashtags:
            hashtags.append("#" + tag)
    if hashtags:
        sources["tags"] = observation_id
    return CleanParts(title=values.get("title"), text=values.get("text"), transcript=values.get("transcript"), ocr=values.get("ocr"),
                      hashtags=tuple(hashtags), sources=MappingProxyType(sources), removed_hashtags=tuple(removed),
                      removed_lines=removed_lines)


def compose_parts(parts: CleanParts, include: tuple[str, ...], part_chars: Mapping[str, int], total_chars: int | None,
                  skip: frozenset[str] = frozenset()) -> ComposedText:
    """Join cleaned parts the way `compose_text` does: dedupe, cut to caps and budget, then add missing hashtags.

    Args:
        parts: Cleaned parts of one document.
        include: Parts to join, in output order (`tags` last when present).
        part_chars: Character cap per part.
        total_chars: Character budget of the whole text, or None.
        skip: Parts left out for this document only (the recipe's similarity gate).

    Returns:
        Composed text and its part provenance; hashtag and boilerplate removals come from `parts`.
    """

    normalized_parts: list[str] = []
    texts: list[str] = []
    included: list[TextPart] = []
    remaining = total_chars
    for name in include:
        if name == "tags" or name in skip:
            continue
        value = parts.get(name)
        if not value or value in normalized_parts:
            continue
        normalized_parts.append(value)
        piece, truncated = _fit(value, part_chars.get(name), remaining)
        if piece:
            texts.append(piece)
            included.append(TextPart(name, parts.sources.get(name, ""), len(piece), truncated))
            remaining = None if remaining is None else remaining - len(piece) - 1
    if "tags" in include and "tags" not in skip:
        joined = "\n".join(normalized_parts).casefold()
        # Whole-hashtag match so "#vang" does not count as present inside "#vangbac".
        hashtags = [tag for tag in parts.hashtags if not re.search(r"(?<!\w)" + re.escape(tag.casefold()) + r"(?!\w)", joined)]
        if hashtags:
            piece, truncated = _fit(" ".join(hashtags), part_chars.get("tags"), remaining)
            if piece:
                texts.append(piece)
                included.append(TextPart("tags", parts.sources.get("tags", ""), len(piece), truncated))
    return ComposedText("\n".join(texts), tuple(included), parts.removed_hashtags, parts.removed_lines)
