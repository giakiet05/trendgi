"""Add transcripts scraped after the fact to stored items as synthetic observations.

Replaying the backfill file through Kafka would be ignored because its event IDs are already stored,
so each successful transcript becomes one extra observation of its item: a copy of the item's latest
observation with the transcript, no metrics, collected 1 ms earlier so it never becomes the latest,
and Kafka coordinates on a topic that does not exist. Document building then borrows the transcript
like any older successful transcript. Everything written can be removed with
`db.item_observations.deleteMany({"kafka.topic": "backfill-transcripts"})`.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid5

from pymongo.errors import BulkWriteError

from trend_processor.config import MongoTarget
from trend_processor.preprocessing.identity import content_item_id
from trend_processor.preprocessing.selection import latest_observation, parse_utc
from trend_processor.steps.batching import chunked
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import observations_by_item

logger = logging.getLogger("trend_processor.transcript_backfill")

TRANSCRIPT_TOPIC = "backfill-transcripts"
TRANSCRIPT_NAMESPACE = UUID("5b1e8f63-2f1d-4c64-9a52-6c7ad0a1e2f4")
BATCH = 1000


def transcript_observation_doc(latest: Mapping[str, object], transcript: Mapping[str, object], *, event_id: str,
                               line: int, imported_at: datetime, ingest_run_id: str = "lab-import-transcripts") -> dict:
    """Build a synthetic observation carrying a backfilled transcript for one item.

    Args:
        latest: Latest stored observation of the item.
        transcript: Successful transcript from the backfill file.
        event_id: Event ID of the backfill row (makes the synthetic ID deterministic).
        line: Line number in the backfill file (the fake Kafka offset).
        imported_at: Import time.
        ingest_run_id: Label stored in `ingest_run_id` to tell imports apart.

    Returns:
        Observation document.
    """

    synthetic_id = str(uuid5(TRANSCRIPT_NAMESPACE, event_id))
    collected = parse_utc(str(latest["collected_at"])) - timedelta(milliseconds=1)
    return {**latest, "_id": synthetic_id, "event_id": synthetic_id,
            "content": {**dict(latest["content"]), "transcript": dict(transcript)}, "metrics": None,
            "collected_at": collected.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "kafka": {"topic": TRANSCRIPT_TOPIC, "partition": 0, "offset": line},
            "ingest_run_id": ingest_run_id, "stored_at": imported_at}


def read_transcripts(path: Path) -> tuple[dict[str, tuple[int, str, dict]], dict[str, int]]:
    """Read the successful transcripts of a backfill file.

    Args:
        path: Raw-event JSON Lines with `content.transcript`.

    Returns:
        `(line, event_id, transcript)` per content item ID (the last row of an item wins, matching
        its latest observation) and the counters `rows` and `transcripts`.

    Raises:
        OSError: The file cannot be read.
        ValueError: A line is not JSON.
    """

    counts = {"rows": 0, "transcripts": 0}
    wanted: dict[str, tuple[int, str, dict]] = {}
    with path.open(encoding="utf-8") as handle:
        for line, raw in enumerate(handle, start=1):
            counts["rows"] += 1
            row = json.loads(raw)
            transcript = (row.get("content") or {}).get("transcript")
            if not transcript or transcript.get("status") != "SUCCESS" or not transcript.get("text"):
                continue
            counts["transcripts"] += 1
            wanted[content_item_id(row["source"], row["external_id"])] = (line, row["event_id"], transcript)
    return wanted, counts


def import_transcripts(target: MongoTarget, path: Path, *, ingest_run_id: str, dry_run: bool = False) -> dict[str, int]:
    """Insert one synthetic observation per stored item that has a backfilled transcript.

    Items whose latest observation already has a successful transcript, and items not stored, are
    skipped. Rerunning inserts nothing new: synthetic IDs are derived from the backfill event IDs.

    Args:
        target: MongoDB holding `item_observations`.
        path: Raw-event JSON Lines with `content.transcript` (the transcript backfill output).
        ingest_run_id: Label stored on every inserted observation.
        dry_run: Count what would be inserted without writing.

    Returns:
        Counters: file rows, successful transcripts, items found, inserted (or `would_insert` in a dry
        run), already imported, skipped because the latest observation has a transcript, items missing.

    Raises:
        pymongo.errors.BulkWriteError: An insert failed for another reason than an existing ID.
    """

    wanted, counts = read_transcripts(path)
    counts.update({"items_found": 0, "inserted": 0, "would_insert": 0, "already_imported": 0,
                   "latest_has_transcript": 0, "items_missing": 0})
    imported_at = datetime.now(timezone.utc)
    with connect(target) as client:
        collection = client[target.database][OBSERVATIONS]
        for chunk in chunked(sorted(wanted), BATCH):
            grouped = observations_by_item(collection, chunk)
            documents = []
            for item_id in chunk:
                stored = grouped.get(item_id, [])
                history = [observation for observation in stored if observation["kafka"]["topic"] != TRANSCRIPT_TOPIC]
                if not history:
                    counts["items_missing"] += 1
                    continue
                counts["items_found"] += 1
                latest = latest_observation(history)
                if ((latest.get("content") or {}).get("transcript") or {}).get("status") == "SUCCESS":
                    counts["latest_has_transcript"] += 1
                    continue
                line, event_id, transcript = wanted[item_id]
                document = transcript_observation_doc(latest, transcript, event_id=event_id, line=line, imported_at=imported_at,
                                                      ingest_run_id=ingest_run_id)
                if any(observation["_id"] == document["_id"] for observation in stored):
                    counts["already_imported"] += 1
                    continue
                documents.append(document)
            if dry_run:
                counts["would_insert"] += len(documents)
                continue
            if documents:
                counts["inserted"] += _insert(collection, documents, counts)
    logger.info("transcripts imported", extra={"database": target.database, "dry_run": dry_run, "counts": counts})
    return counts


def _insert(collection, documents: list[dict], counts: dict[str, int]) -> int:
    """Insert documents, counting duplicate IDs as already imported; return how many were inserted."""

    try:
        return len(collection.insert_many(documents, ordered=False).inserted_ids)
    except BulkWriteError as error:
        failures = error.details.get("writeErrors", [])
        duplicates = sum(1 for failure in failures if failure.get("code") == 11000)
        if duplicates != len(failures):
            raise
        counts["already_imported"] += duplicates
        return error.details.get("nInserted", 0)
