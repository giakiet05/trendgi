"""Select observations and derive item summaries and analysis documents."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from trend_processor.preprocessing.cleaning import (
    GENERIC_HASHTAGS,
    channel_key,
    junk_flags,
)
from trend_processor.preprocessing.compose import (
    SHORT_TEXT_CHARS,
    clean_parts,
    compose_text,
    options_for,
)
from trend_processor.preprocessing.identity import document_id

logger = logging.getLogger(__name__)
# Maximum forward clock skew tolerated on `published_at` before clamping to `collected_at` (plan v0.9.14 Phase 2).
FUTURE_PUBLISHED_TOLERANCE = timedelta(minutes=15)


def clamp_published_at(published: datetime | None, collected: datetime, *, source: str = "", url: str = "") -> datetime | None:
    """Clamp future `published_at` timestamps caused by broken RSS/timezone headers to `collected_at`.

    Args:
        published: Parsed UTC publication timestamp, or None.
        collected: Parsed UTC collection timestamp.
        source: Optional platform name for structured warning logs.
        url: Optional canonical item URL for structured warning logs.

    Returns:
        Original `published` when within `FUTURE_PUBLISHED_TOLERANCE` of `collected`, else `collected`.
    """

    if published is None:
        return None
    if published > collected + FUTURE_PUBLISHED_TOLERANCE:
        logger.warning(
            "clamped future published_at to collected_at",
            extra={"source": source, "url": url, "published_at": published.isoformat(), "collected_at": collected.isoformat()},
        )
        return collected
    return published


def item_published_at(observations: Sequence[dict]) -> datetime | None:
    """Return the publish time of an item: the first one reported, never later than its latest crawl.

    Args:
        observations: Non-empty observations of one item, in any order.

    Returns:
        Publish time, or None when no observation reported one.
    """

    ordered = sorted(observations, key=observation_order)
    latest = ordered[-1]
    reported = next((parse_utc(obs["published_at"]) for obs in ordered if obs.get("published_at")), None)
    return clamp_published_at(reported, parse_utc(latest["collected_at"]), source=latest.get("source", ""), url=latest.get("url", ""))


def content_hash(document: Mapping) -> str:
    """Fingerprint everything Processing reads from a document, so an unchanged one is not written again.

    The hash covers the cleaned output, so new boilerplate hashtags of the channel or new cleaning rules change it even
    when the post itself did not.

    Args:
        document: Built `item_documents` document.

    Returns:
        SHA-256 hex digest.
    """

    published = document["published_at"]
    payload = [document["preprocessing_version"], document["source"], document["channel"],
               published.isoformat() if published else None, document["analysis_text"], document["parts"]]
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def parse_utc(value: str) -> datetime:
    """Parse a contract ISO timestamp into an aware UTC datetime.

    Args:
        value: ISO-8601 string with `Z` or an explicit UTC offset.

    Returns:
        Timezone-aware UTC datetime.

    Raises:
        ValueError: The value is not a timezone-aware ISO timestamp.
    """

    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp without timezone: {value!r}")
    return parsed.astimezone(timezone.utc)


def observation_order(observation: dict) -> tuple:
    """Return a deterministic ordering key: collection time, then Kafka coordinates."""

    kafka = observation["kafka"]
    return (parse_utc(observation["collected_at"]), kafka["topic"], kafka["partition"], kafka["offset"])


def latest_observation(observations: Sequence[dict]) -> dict:
    """Return the most recently collected observation.

    Args:
        observations: Non-empty observations of one item.

    Returns:
        Observation with the greatest `observation_order`.

    Raises:
        ValueError: No observations were given.
    """

    if not observations:
        raise ValueError("an item needs at least one observation")
    return max(observations, key=observation_order)


def transcript_observation(observations: Sequence[dict], latest: dict) -> dict | None:
    """Pick the observation whose transcript feeds the document.

    The latest observation wins when its transcript succeeded. Otherwise the
    most recent older observation with a successful transcript is borrowed,
    because a later timeout does not prove the subtitles disappeared.

    Args:
        observations: All observations of one item.
        latest: Result of `latest_observation`.

    Returns:
        Observation providing transcript text, or None when none succeeded.
    """

    if _transcript_text(latest) is not None:
        return latest
    successful = [obs for obs in observations if _transcript_text(obs) is not None]
    return max(successful, key=observation_order) if successful else None


@dataclass(frozen=True)
class ItemSummary:
    """Current-state fields of one content item derived from all its observations.

    Attributes:
        fields: Values to `$set` on the `content_items` document.
        published_at_conflict: Observations reported different publication times.
    """

    fields: dict
    published_at_conflict: bool


def summarize_item(item_id: str, observations: Sequence[dict]) -> ItemSummary:
    """Recompute item fields from its full observation history (idempotent).

    `published_at` is the first non-null value in collection order and is not
    replaced by later observations; conflicting values are only flagged.

    Args:
        item_id: Content item ID shared by the observations.
        observations: Every stored observation of the item.

    Returns:
        Item fields and a published-at conflict flag.
    """

    ordered = sorted(observations, key=observation_order)
    latest = ordered[-1]
    collected_latest = parse_utc(latest["collected_at"])
    published = {parse_utc(obs["published_at"]) for obs in ordered if obs.get("published_at")}
    return ItemSummary(
        fields={
            "_id": item_id,
            "source": latest["source"],
            "external_id": latest["external_id"],
            "content_type": latest["content_type"],
            "canonical_url": latest["url"],
            "published_at": item_published_at(ordered),
            "author_external_id": latest["author"]["external_id"],
            "first_seen_at": parse_utc(ordered[0]["collected_at"]),
            "last_seen_at": collected_latest,
            "observation_count": len(ordered),
            "latest_observation_id": latest["_id"],
        },
        published_at_conflict=len(published) > 1,
    )


@dataclass(frozen=True)
class DocumentResult:
    """Built analysis document and diagnostics.

    Attributes:
        document: Full `item_documents` document.
        transcript_borrowed: Transcript came from an older observation.
        junk: Rules the text breaks (`EXCLUDING_FLAGS` names); such a document is not stored.
        hashtags_removed: Boilerplate hashtags were removed from the text.
        ocr_included: Text read from images is part of the document.
    """

    document: dict
    transcript_borrowed: bool
    junk: tuple[str, ...] = ()
    hashtags_removed: bool = False
    ocr_included: bool = False


def build_document(
    item_id: str,
    observations: Sequence[dict],
    *,
    version: str,
    run_id: str,
    built_at: datetime,
    signatures: Mapping[str, frozenset[str]] | None = None,
    ocr: str | None = None,
) -> DocumentResult:
    """Build the analysis document of one item for one preprocessing version.

    Title, text and tags always come from the latest observation; an empty
    latest text is a real observation and is never replaced by older content.
    Generic and channel-signature hashtags are removed from the analysis text, and
    junk rules are reported in the result; the caller does not store such a document.

    Args:
        item_id: Content item ID.
        observations: Every stored observation of the item.
        version: Preprocessing rule version.
        run_id: Processing run building the document.
        built_at: Build timestamp (UTC).
        signatures: Signature hashtags per channel key (see `cleaning.signature_hashtags`).
        ocr: Text read from the latest observation's images, when OCR results exist.

    Returns:
        Document and whether its transcript was borrowed.
    """

    latest = latest_observation(observations)
    transcript_source = transcript_observation(observations, latest)
    content = latest["content"]
    channel = channel_key(latest["source"], latest.get("author"))
    drop = GENERIC_HASHTAGS | (signatures or {}).get(channel, frozenset())
    composed = compose_text(
        title=content.get("title"),
        body=content.get("text"),
        tags=content.get("tags"),
        observation_id=latest["_id"],
        transcript=_transcript_text(transcript_source) if transcript_source else None,
        transcript_observation_id=transcript_source["_id"] if transcript_source else None,
        drop_hashtags=drop,
        source=latest["source"],
        options=options_for(version),
        ocr=ocr,
    )
    # Cleaned parts kept apart so Processing can compose other recipes (plan v0.8 section 3.19, ADR-0035);
    # `analysis_text` stays the default recipe, identical to document v3.
    parts = clean_parts(
        title=content.get("title"),
        body=content.get("text"),
        tags=content.get("tags"),
        observation_id=latest["_id"],
        transcript=_transcript_text(transcript_source) if transcript_source else None,
        transcript_observation_id=transcript_source["_id"] if transcript_source else None,
        drop_hashtags=drop,
        source=latest["source"],
        ocr=ocr,
    )
    junk = junk_flags(latest["source"], channel, composed.text)
    collected_latest = parse_utc(latest["collected_at"])
    document = {
        "_id": document_id(item_id, version),
        "content_item_id": item_id,
        "preprocessing_version": version,
        "observation_id": latest["_id"],
        "source": latest["source"],
        "channel": channel,
        "published_at": item_published_at(observations),
        "collected_at": collected_latest,
        "analysis_text": composed.text,
        "char_length": len(composed.text),
        "parts": parts.to_document(),
        "built_by_run_id": run_id,
        "built_at": built_at,
    }
    document["content_sha256"] = content_hash(document)
    borrowed = transcript_source is not None and transcript_source is not latest and any(
        part.part == "transcript" for part in composed.parts
    )
    broken = {"empty_text": not composed.text, "short_text": 0 < len(composed.text) < SHORT_TEXT_CHARS,
              "bot_author": junk.bot_author, "reply": junk.reply, "low_content": junk.low_content}
    return DocumentResult(document, borrowed, tuple(name for name, value in broken.items() if value),
                          bool(composed.removed_hashtags), any(part.part == "ocr" for part in composed.parts))


def _transcript_text(observation: dict) -> str | None:
    """Return successful transcript text of an observation, else None."""

    transcript = observation["content"].get("transcript")
    if not transcript or transcript.get("status") != "SUCCESS":
        return None
    return transcript.get("text") or None
