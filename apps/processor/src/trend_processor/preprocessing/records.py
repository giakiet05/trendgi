"""Turn one Kafka record into an observation document or a rejection reason."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from trend_contracts import RAW_TOPIC_BY_SOURCE
from trend_contracts.validation import validate_raw_post

from trend_processor.preprocessing.identity import content_item_id

_MAX_MESSAGE_CHARS = 300


@dataclass(frozen=True)
class KafkaRecord:
    """Kafka coordinates and raw value bytes of one record.

    Attributes:
        topic: Kafka topic.
        partition: Partition number.
        offset: Offset within the partition.
        value: Raw value bytes; None for tombstones.
    """

    topic: str
    partition: int
    offset: int
    value: bytes | None


@dataclass(frozen=True)
class Rejection:
    """Reason a record cannot become an observation.

    Attributes:
        code: Stable reason code used for run counters.
        message: Bounded diagnostic message without payload content.
    """

    code: str
    message: str


def parse_record(record: KafkaRecord, *, run_id: str, stored_at: datetime) -> dict | Rejection:
    """Validate a raw event and build its immutable observation document.

    The raw event is copied unchanged; only `_id`, `content_item_id`, `kafka`,
    `ingest_run_id` and `stored_at` are added.

    Args:
        record: Kafka record to parse.
        run_id: Processing run performing the ingest.
        stored_at: Persistence timestamp (UTC).

    Returns:
        Observation document, or a Rejection with code EMPTY_VALUE,
        INVALID_ENCODING, INVALID_JSON, INVALID_CONTRACT or TOPIC_SOURCE_MISMATCH.
    """

    event = decode_event(record.value)
    if isinstance(event, Rejection):
        return event
    return observation_from_event(event, topic=record.topic, partition=record.partition, offset=record.offset,
                                  run_id=run_id, stored_at=stored_at)


def decode_event(value: bytes | None) -> object | Rejection:
    """Decode UTF-8 JSON bytes without validating the contract.

    Args:
        value: Raw bytes; None for Kafka tombstones.

    Returns:
        Decoded JSON value, or a Rejection with EMPTY_VALUE, INVALID_ENCODING or INVALID_JSON.
    """

    if value is None:
        return Rejection("EMPTY_VALUE", "Kafka record has no value")
    try:
        text = value.decode("utf-8")
    except UnicodeDecodeError as error:
        return Rejection("INVALID_ENCODING", _bounded(str(error)))
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        return Rejection("INVALID_JSON", _bounded(f"{error.msg} at line {error.lineno} column {error.colno}"))


def observation_from_event(
    event: object,
    *,
    topic: str,
    partition: int,
    offset: int,
    run_id: str,
    stored_at: datetime,
) -> dict | Rejection:
    """Validate a decoded event and add the five processor fields.

    Args:
        event: Decoded JSON value.
        topic: Topic (or, for file input, the topic its source would use).
        partition: Kafka partition (0 for file input).
        offset: Kafka offset (line number for file input).
        run_id: Run performing the ingest.
        stored_at: Persistence timestamp (UTC).

    Returns:
        Observation document, or a Rejection with INVALID_CONTRACT or TOPIC_SOURCE_MISMATCH.
    """

    try:
        validate_raw_post(event)
    except (ValueError, TypeError, AttributeError) as error:
        return Rejection("INVALID_CONTRACT", _bounded(str(error)))
    expected_topic = RAW_TOPIC_BY_SOURCE.get(event["source"])
    if expected_topic != topic:
        return Rejection("TOPIC_SOURCE_MISMATCH", f"source {event['source']} does not belong to topic {topic}")
    return {
        **event,
        "_id": event["event_id"],
        "content_item_id": content_item_id(event["source"], event["external_id"]),
        "kafka": {"topic": topic, "partition": partition, "offset": offset},
        "ingest_run_id": run_id,
        "stored_at": stored_at,
    }


def _bounded(message: str) -> str:
    """Truncate diagnostic text so logs and counters stay small."""

    return message if len(message) <= _MAX_MESSAGE_CHARS else message[: _MAX_MESSAGE_CHARS - 3] + "..."
