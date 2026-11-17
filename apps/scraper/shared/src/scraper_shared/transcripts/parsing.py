"""Parse observed subtitle text while retaining Vietnamese and cue timings."""

import json
import math
import re
from html import unescape
from xml.etree import ElementTree

from scraper_shared.transcripts.models import TranscriptError


def clean_caption(text: str) -> str:
    """Return decoded caption text with markup/spacing removed; preserve words, numbers, punctuation, and Vietnamese."""
    return " ".join(unescape(re.sub(r"<[^>]*>", "", text)).split())


def parse_subtitles(payload: str, *, max_segments: int = 10000) -> list[dict]:
    """Parse public JSON3/utterances, XML, or VTT/SRT captions into timed text; reject malformed or empty payloads."""
    stripped = payload.lstrip()
    if not stripped:
        raise TranscriptError("EMPTY_SUBTITLES")
    segments: list[dict] = []
    try:
        if stripped.startswith("{"):
            data = json.loads(payload)
            if "events" in data:
                for event in data["events"]:
                    text = clean_caption("".join(segment.get("utf8", "") for segment in event.get("segs", [])))
                    if text:
                        segments.append({"text": text, "start": event["tStartMs"] / 1000 if "tStartMs" in event else None,
                                         "duration": event["dDurationMs"] / 1000 if "dDurationMs" in event else None})
            elif "utterances" in data:
                for utterance in data["utterances"]:
                    text = clean_caption(utterance.get("text", ""))
                    if text:
                        start, end = utterance.get("start_time"), utterance.get("end_time")
                        segments.append({"text": text, "start": start / 1000 if start is not None else None,
                                         "duration": (end - start) / 1000 if start is not None and end is not None else None})
            else:
                raise TranscriptError("SUBTITLE_PARSE_ERROR")
        elif stripped.startswith("<"):
            root = ElementTree.fromstring(payload)  # noqa: S314 - expat >= 2.4.1 blocks entity expansion; ElementTree resolves no external entities
            if root.tag.rsplit("}", 1)[-1] not in ("transcript", "timedtext"):
                raise TranscriptError("SUBTITLE_PARSE_ERROR")
            for element in root.iter():
                if element.tag.rsplit("}", 1)[-1] not in ("text", "p"):
                    continue
                text = clean_caption("".join(element.itertext()))
                if text:
                    start, duration = element.get("start"), element.get("dur")
                    segments.append({"text": text, "start": float(start) if start is not None else float(element.get("t")) / 1000 if element.get("t") else None,
                                     "duration": float(duration) if duration is not None else float(element.get("d")) / 1000 if element.get("d") else None})
        else:
            for block in re.split(r"\r?\n\s*\r?\n", payload):
                lines = block.splitlines()
                timing = next((index for index, line in enumerate(lines) if "-->" in line), None)
                if timing is None:
                    continue
                text = clean_caption(" ".join(lines[timing + 1:]))
                if text:
                    bounds = lines[timing].split("-->")
                    start, end = parse_timestamp(bounds[0].strip()), parse_timestamp(bounds[1].strip().split()[0])
                    segments.append({"text": text, "start": start, "duration": end - start})
    except (json.JSONDecodeError, ElementTree.ParseError, TypeError, ValueError, KeyError, AttributeError, OverflowError):
        raise TranscriptError("SUBTITLE_PARSE_ERROR") from None
    if not segments:
        raise TranscriptError("EMPTY_SUBTITLES")
    if len(segments) > max_segments:
        raise TranscriptError("TOO_MANY_SEGMENTS")
    for segment in segments:
        for field in ("start", "duration"):
            value = segment[field]
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise TranscriptError("SUBTITLE_PARSE_ERROR")
    return segments


def parse_timestamp(value: str) -> float:
    """Convert a VTT/SRT MM:SS or HH:MM:SS timestamp to seconds; raise ValueError for invalid fields."""
    parts = value.replace(",", ".").split(":")
    if len(parts) not in (2, 3):
        raise ValueError("Invalid caption timestamp")
    result = 0.0
    for part in parts:
        result = result * 60 + float(part)
    return result
