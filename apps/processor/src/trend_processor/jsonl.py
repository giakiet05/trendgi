"""Run the preprocessing rules on a JSONL export in plain single-threaded Python.

Uses the exact functions Spark executors call, without Spark, Kafka or MongoDB,
so results are comparable and the run doubles as a single-thread baseline.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
from collections import Counter, defaultdict
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid7

from trend_contracts import RAW_TOPIC_BY_SOURCE

from trend_processor.preprocessing.cleaning import signatures_from_observations
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.preprocessing.records import (
    Rejection,
    decode_event,
    observation_from_event,
)
from trend_processor.preprocessing.selection import build_document, summarize_item

logger = logging.getLogger("trend_processor.jsonl")

MAX_LISTED_REJECTIONS = 1000
# Only fields read by summarize_item/build_document are kept in memory.
_KEPT_FIELDS = ("_id", "content_item_id", "source", "external_id", "content_type", "url", "published_at", "collected_at", "kafka")


def preprocess_jsonl(
    input_path: Path,
    output_dir: Path,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict:
    """Validate, deduplicate and build items and documents from a raw-event JSONL file.

    Writes `items.jsonl`, `documents.jsonl` and `report.json` into a new
    directory. Output appears atomically: it is assembled in a sibling
    temporary directory and renamed only after every file is written.

    Args:
        input_path: JSONL file of raw events, one per line (blank lines ignored).
        output_dir: Directory to create; must not exist.
        clock: UTC time source.

    Returns:
        The report dictionary also written to `report.json`.

    Raises:
        FileNotFoundError: The input file does not exist.
        FileExistsError: The output directory already exists.
        OSError: Reading or writing failed.
    """

    if not input_path.is_file():
        raise FileNotFoundError(f"input file not found: {input_path}")
    if output_dir.exists():
        raise FileExistsError(f"output already exists: {output_dir}; choose a new directory")
    run_id = f"file-{uuid7()}"
    started_at = clock()
    started = time.perf_counter()

    counts: Counter[str] = Counter()
    rejections: list[dict] = []
    seen_events: set[str] = set()
    observations: dict[str, list[dict]] = defaultdict(list)
    digest = hashlib.sha256()
    with input_path.open("rb") as stream:
        for line_number, line in enumerate(stream, 1):
            digest.update(line)
            if not line.strip():
                continue
            counts["records_read"] += 1
            result = _parse_line(line.rstrip(b"\r\n"), line_number, run_id, started_at)
            if isinstance(result, Rejection):
                counts[f"rejected_{result.code}"] += 1
                if len(rejections) < MAX_LISTED_REJECTIONS:
                    rejections.append({"line": line_number, "code": result.code, "message": result.message})
                continue
            if result["_id"] in seen_events:
                counts["replayed"] += 1
                continue
            seen_events.add(result["_id"])
            counts["accepted"] += 1
            observations[result["content_item_id"]].append(_slim(result))
    parsed = time.perf_counter()

    built_at = clock()
    signatures = signatures_from_observations(observations)
    items: list[dict] = []
    documents: list[dict] = []
    for item_id in sorted(observations):
        history = observations[item_id]
        summary = summarize_item(item_id, history)
        result = build_document(item_id, history, version=PREPROCESSING_VERSION, run_id=run_id, built_at=built_at,
                                signatures=signatures)
        items.append(summary.fields)
        documents.append(result.document)
        counts["published_at_conflicts"] += summary.published_at_conflict
        counts["empty_text"] += result.document["flags"]["empty_text"]
        counts["short_text"] += result.document["flags"]["short_text"]
        for name in ("bot_author", "reply", "low_content"):
            counts[name] += result.document["flags"][name]
        counts["hashtags_removed"] += bool(result.document["removed_hashtags"])
        counts["transcript_borrowed"] += result.transcript_borrowed
    counts["items"] = len(items)
    counts["documents"] = len(documents)
    built = time.perf_counter()

    report = {
        "run_id": run_id,
        "preprocessing_version": PREPROCESSING_VERSION,
        "input": {"path": str(input_path), "sha256": digest.hexdigest()},
        "started_at": started_at,
        "counts": dict(sorted(counts.items())),
        "rejections": rejections,
        "rejections_truncated": sum(v for k, v in counts.items() if k.startswith("rejected_")) > len(rejections),
        "timings_seconds": {"parse_validate": round(parsed - started, 3), "build": round(built - parsed, 3)},
    }
    temporary = output_dir.with_name(f".{output_dir.name}.tmp-{uuid7()}")
    temporary.mkdir(parents=True)
    try:
        _write_jsonl(temporary / "items.jsonl", items)
        _write_jsonl(temporary / "documents.jsonl", documents)
        report["timings_seconds"]["write"] = round(time.perf_counter() - built, 3)
        report["timings_seconds"]["total"] = round(time.perf_counter() - started, 3)
        (temporary / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=_json_default) + "\n",
                                               encoding="utf-8")
        temporary.rename(output_dir)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    logger.info("jsonl preprocessing finished", extra={"run_id": run_id, "counts": report["counts"]})
    return report


def _parse_line(line: bytes, line_number: int, run_id: str, stored_at: datetime) -> dict | Rejection:
    """Decode one line and validate it as if it came from its source's topic, offset = line number."""

    event = decode_event(line)
    if isinstance(event, Rejection):
        return event
    source = event.get("source") if isinstance(event, dict) else None
    topic = RAW_TOPIC_BY_SOURCE.get(source, "file") if isinstance(source, str) else "file"
    return observation_from_event(event, topic=topic, partition=0, offset=line_number, run_id=run_id, stored_at=stored_at)


def _slim(observation: dict) -> dict:
    """Keep only the fields document and item building read, to bound memory."""

    content = observation["content"]
    slim = {key: observation[key] for key in _KEPT_FIELDS}
    slim["author"] = {"external_id": observation["author"]["external_id"], "username": observation["author"].get("username")}
    slim["content"] = {key: content.get(key) for key in ("title", "text", "tags", "transcript") if key in content}
    return slim


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write rows as UTF-8 JSON lines with ISO-8601 UTC datetimes."""

    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, separators=(",", ":"), default=_json_default) + "\n")


def _json_default(value: object) -> str:
    """Serialize datetimes as ISO-8601 with a `Z` suffix."""

    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    raise TypeError(f"cannot serialize {type(value).__name__}")
