"""Compose title, text, transcript and tags into one analysis text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from trend_processor.preprocessing.cleaning import strip_hashtags
from trend_processor.preprocessing.normalize import normalize_text

# Bump PREPROCESSING_VERSION whenever any rule in this package changes output text.
PREPROCESSING_VERSION = "v2"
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
        removed_hashtags: Boilerplate hashtags removed from the text, without `#`.
    """

    text: str
    parts: tuple[TextPart, ...]
    removed_hashtags: tuple[str, ...] = ()


def compose_text(
    *,
    title: str | None,
    body: str | None,
    tags: list[str] | None,
    observation_id: str,
    transcript: str | None = None,
    transcript_observation_id: str | None = None,
    drop_hashtags: frozenset[str] = frozenset(),
) -> ComposedText:
    """Join normalized parts in the order title, text, transcript, tags.

    Identical normalized parts are kept once. Tags are appended as hashtags
    only when the hashtag is not already present in the composed text.
    Boilerplate hashtags and lone `/` separator lines are removed from every part.

    Args:
        title: Raw `content.title`.
        body: Raw `content.text`.
        tags: Raw `content.tags`.
        observation_id: Observation providing title, text and tags.
        transcript: Successful transcript text, possibly from an older observation.
        transcript_observation_id: Observation providing the transcript.
        drop_hashtags: Case-folded boilerplate hashtags (without `#`) to remove.

    Returns:
        Composed text and its part provenance.
    """

    texts: list[str] = []
    parts: list[TextPart] = []
    removed: list[str] = []
    candidates = (
        ("title", title, observation_id),
        ("text", body, observation_id),
        ("transcript", transcript, transcript_observation_id or observation_id),
    )
    for name, value, source_id in candidates:
        if not value:
            continue
        normalized, dropped = strip_hashtags(normalize_text(value, is_html=name in HTML_TEXT_PARTS), drop_hashtags)
        removed.extend(tag for tag in dropped if tag not in removed)
        if normalized and normalized not in texts:
            texts.append(normalized)
            parts.append(TextPart(name, source_id))
    hashtags = _missing_hashtags(tags or [], "\n".join(texts))
    removed.extend(tag[1:].casefold() for tag in hashtags if tag[1:].casefold() in drop_hashtags and tag[1:].casefold() not in removed)
    hashtags = [tag for tag in hashtags if tag[1:].casefold() not in drop_hashtags]
    if hashtags:
        texts.append(" ".join(hashtags))
        parts.append(TextPart("tags", observation_id))
    return ComposedText("\n".join(texts), tuple(parts), tuple(removed))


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
