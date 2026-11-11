"""Compose title, text, transcript and tags into one analysis text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from trend_processor.preprocessing.normalize import normalize_text

# Bump PREPROCESSING_VERSION whenever any rule in this package changes output text.
PREPROCESSING_VERSION = "v1"
SHORT_TEXT_CHARS = 24
# Parts parsed as HTML; empty by default because no source is confirmed to send markup.
HTML_TEXT_PARTS: frozenset[str] = frozenset()


@dataclass(frozen=True)
class TextPart:
    """One contributed part and the observation it came from.

    Attributes:
        part: `title`, `text`, `transcript` or `tags`.
        observation_id: Event ID of the source observation.
    """

    part: str
    observation_id: str


@dataclass(frozen=True)
class ComposedText:
    """Normalized analysis text with provenance of each included part.

    Attributes:
        text: Parts joined by newlines; empty when nothing usable exists.
        parts: Included parts in output order.
    """

    text: str
    parts: tuple[TextPart, ...]


def compose_text(
    *,
    title: str | None,
    body: str | None,
    tags: list[str] | None,
    observation_id: str,
    transcript: str | None = None,
    transcript_observation_id: str | None = None,
) -> ComposedText:
    """Join normalized parts in the order title, text, transcript, tags.

    Identical normalized parts are kept once. Tags are appended as hashtags
    only when the hashtag is not already present in the composed text.

    Args:
        title: Raw `content.title`.
        body: Raw `content.text`.
        tags: Raw `content.tags`.
        observation_id: Observation providing title, text and tags.
        transcript: Successful transcript text, possibly from an older observation.
        transcript_observation_id: Observation providing the transcript.

    Returns:
        Composed text and its part provenance.
    """

    texts: list[str] = []
    parts: list[TextPart] = []
    candidates = (
        ("title", title, observation_id),
        ("text", body, observation_id),
        ("transcript", transcript, transcript_observation_id or observation_id),
    )
    for name, value, source_id in candidates:
        if not value:
            continue
        normalized = normalize_text(value, is_html=name in HTML_TEXT_PARTS)
        if normalized and normalized not in texts:
            texts.append(normalized)
            parts.append(TextPart(name, source_id))
    hashtags = _missing_hashtags(tags or [], "\n".join(texts))
    if hashtags:
        texts.append(" ".join(hashtags))
        parts.append(TextPart("tags", observation_id))
    return ComposedText("\n".join(texts), tuple(parts))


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
