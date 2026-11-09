"""Validate the additive transcript field without changing older raw events."""

from datetime import datetime, timezone
import math
import re

from trend_contracts import Transcript


def validate_transcript(value: object) -> None:
    """Validate current text-only outcomes and read legacy cues without requiring them."""

    if not isinstance(value, dict) or set(value) - {"segments"} != set(Transcript.__required_keys__):
        raise ValueError("event.content.transcript must contain the documented fields")
    status = value["status"]
    if status not in {"SUCCESS", "NO_TRACKS_OBSERVED", "LANGUAGE_UNAVAILABLE", "FAILED", "SKIPPED"}:
        raise ValueError("event.content.transcript.status is invalid")
    try:
        observed = datetime.fromisoformat(value["observed_at"].replace("Z", "+00:00"))
        valid_time = observed.tzinfo is not None and observed.utcoffset() == timezone.utc.utcoffset(observed)
    except (ValueError, TypeError, AttributeError):
        valid_time = False
    if not valid_time:
        raise ValueError("event.content.transcript.observed_at must be UTC")
    for name in ("language", "provenance"):
        if value[name] is not None and (not isinstance(value[name], str) or not value[name]):
            raise ValueError("event.content.transcript metadata is invalid")
    if value["is_generated"] is not None and type(value["is_generated"]) is not bool:
        raise ValueError("event.content.transcript.is_generated is invalid")
    code = value["error_code"]
    if status in {"FAILED", "SKIPPED"}:
        if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,95}", code):
            raise ValueError("event.content.transcript.error_code is invalid")
    elif code is not None:
        raise ValueError("event.content.transcript.error_code requires an unsuccessful attempt")
    # Previously published raw-v2 observations may still contain cues in Kafka.
    segments = value.get("segments", [])
    if not isinstance(segments, list) or len(segments) > 10000:
        raise ValueError("event.content.transcript.segments is invalid")
    if status == "SUCCESS":
        if not isinstance(value["text"], str) or not value["text"].strip() or not value["language"] or not value["provenance"]:
            raise ValueError("Successful transcripts require text and provenance")
    elif value["text"] is not None or segments:
        raise ValueError("Unsuccessful transcripts must not contain text or segments")
    for segment in segments:
        if not isinstance(segment, dict) or set(segment) != {"text", "start", "duration"}:
            raise ValueError("Transcript segment fields are invalid")
        if not isinstance(segment["text"], str) or not segment["text"].strip():
            raise ValueError("Transcript segment text is invalid")
        for field in ("start", "duration"):
            timing = segment[field]
            if timing is not None and (type(timing) not in {int, float} or not math.isfinite(timing) or timing < 0):
                raise ValueError("Transcript timings must be finite nonnegative seconds or null")
