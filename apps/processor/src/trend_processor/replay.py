"""Publish a raw-event JSONL export into Kafka for full-pipeline testing on an isolated broker."""

from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic

from trend_contracts import RAW_TOPIC_BY_SOURCE

logger = logging.getLogger("trend_processor.replay")

# Replay writes old events into raw topics; it is enabled only by the isolated dataset stack.
ALLOW_REPLAY_ENV = "PROCESSOR_ALLOW_REPLAY"


class ReplayNotAllowedError(RuntimeError):
    """Replay was requested outside an explicitly isolated environment."""


def replay_jsonl(path: Path, bootstrap_servers: str, *, partitions: int = 1, allowed: bool) -> dict:
    """Publish each line, byte-for-byte, to the raw topic of its source.

    Keys match the scrapers (`source:external_id`) so partitioning matches production.
    Lines that are not JSON objects with a known source cannot be routed and are skipped.

    Args:
        path: JSONL export of raw events.
        bootstrap_servers: Kafka bootstrap list of the isolated broker.
        partitions: Partition count used when a raw topic must be created.
        allowed: Must be True; set only when `PROCESSOR_ALLOW_REPLAY=1`.

    Returns:
        Counters: lines, published, unroutable, and published per topic.

    Raises:
        ReplayNotAllowedError: Replay is not enabled for this environment.
        FileNotFoundError: The file does not exist.
        RuntimeError: Topic creation or broker delivery failed.
    """

    if not allowed:
        raise ReplayNotAllowedError(f"set {ALLOW_REPLAY_ENV}=1 only on an isolated broker to enable replay")
    if not path.is_file():
        raise FileNotFoundError(f"input file not found: {path}")
    _ensure_topics(bootstrap_servers, partitions)
    producer = Producer({"bootstrap.servers": bootstrap_servers, "acks": "all", "enable.idempotence": True,
                         "linger.ms": 50})
    counts: Counter[str] = Counter()
    failures: list[str] = []

    def delivered(error: object | None, _message: object) -> None:
        """Collect delivery failures reported by the broker."""

        if error is not None:
            failures.append(str(error))

    with path.open("rb") as stream:
        for line in stream:
            value = line.rstrip(b"\r\n")
            if not value.strip():
                continue
            counts["lines"] += 1
            route = _route(value)
            if route is None:
                counts["unroutable"] += 1
                continue
            topic, key = route
            producer.produce(topic, key=key, value=value, on_delivery=delivered)
            producer.poll(0)
            counts["published"] += 1
            counts[f"topic_{topic}"] += 1
    remaining = producer.flush(120)
    if remaining or failures:
        raise RuntimeError(f"Kafka did not confirm {remaining + len(failures)} records; first error: {failures[:1]}")
    result = dict(sorted(counts.items()))
    logger.info("jsonl replay published", extra={"counts": result})
    return result


def _route(value: bytes) -> tuple[str, bytes] | None:
    """Return `(topic, key)` for a line, or None when its source is unknown or JSON is invalid."""

    try:
        event = json.loads(value)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(event, dict):
        return None
    topic = RAW_TOPIC_BY_SOURCE.get(event.get("source"))
    if topic is None:
        return None
    return topic, f"{event['source']}:{event.get('external_id')}".encode("utf-8")


def _ensure_topics(bootstrap_servers: str, partitions: int) -> None:
    """Create missing raw topics; existing topics keep their partition count."""

    if partitions < 1:
        raise ValueError("partitions must be positive")
    admin = AdminClient({"bootstrap.servers": bootstrap_servers})
    futures = admin.create_topics([NewTopic(topic, partitions, 1) for topic in RAW_TOPIC_BY_SOURCE.values()])
    for topic, future in futures.items():
        try:
            future.result(timeout=30)
        except Exception as error:
            if "TOPIC_ALREADY_EXISTS" not in str(error):
                raise RuntimeError(f"cannot create topic {topic}: {error}") from error
