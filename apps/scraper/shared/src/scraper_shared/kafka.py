"""Publish validated scraper events with broker delivery confirmation."""

from __future__ import annotations

import json
import math
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Protocol

from trend_contracts import (
    RAW_TOPIC_BY_SOURCE,
    SOURCE_HEALTH_TOPIC,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from scraper_shared.validation import validate_raw_post, validate_source_health


class PublishError(RuntimeError):
    """Report an unconfirmed or failed Kafka delivery to the caller."""

    def __init__(self, message: str, *, acknowledged_count: int = 0) -> None:
        """Retain the raw records confirmed before failure; pending records are excluded."""

        super().__init__(message)
        self.acknowledged_count = acknowledged_count


class ProducerClient(Protocol):
    """Describe the small producer surface used by KafkaPublisher for testing."""

    def produce(self, topic: str, *, key: bytes, value: bytes, on_delivery: Callable[[object | None, object], None]) -> None:
        """Enqueue one record and register its eventual delivery callback."""

    def poll(self, timeout: float) -> int:
        """Serve delivery callbacks, waiting up to timeout seconds."""

    def flush(self, timeout: float) -> int:
        """Return the count still undelivered after the timeout."""

    def list_topics(self, *, timeout: float) -> object:
        """Fetch broker metadata within the supplied readiness timeout."""


@dataclass(frozen=True, slots=True)
class KafkaConfig:
    """Hold the broker endpoint and bounded delivery timeout."""

    bootstrap_servers: str
    client_id: str
    delivery_timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        """Reject unusable Kafka settings before constructing a producer."""

        if not self.bootstrap_servers.strip() or not self.client_id.strip():
            raise ValueError("Kafka bootstrap_servers and client_id must be nonempty")
        if not math.isfinite(self.delivery_timeout_seconds) or self.delivery_timeout_seconds <= 0:
            raise ValueError("Kafka delivery_timeout_seconds must be positive")


class KafkaPublisher:
    """Share topic routing, serialization, and confirmed delivery across scrapers."""

    def __init__(
        self,
        config: KafkaConfig,
        producer: ProducerClient | None = None,
        *,
        producer_factory: Callable[[], ProducerClient] | None = None,
        reset_cooldown_seconds: float = 10.0,
    ) -> None:
        """Create a Kafka client unless a test or caller supplies one.

        @param config: Broker endpoint and delivery timeout settings.
        @param producer: Optional injected producer for tests (disables auto-recreation).
        @param producer_factory: Optional factory used to construct and recreate producers.
        @param reset_cooldown_seconds: Minimum seconds between automatic readiness resets.
        """

        self._config = config
        self._lock = threading.Lock()
        self._reset_cooldown_seconds = reset_cooldown_seconds
        self._last_reset_at = float("-inf")
        if producer is not None:
            self._producer_factory: Callable[[], ProducerClient] | None = None
            self._producer = producer
        else:
            self._producer_factory = producer_factory or self._build_default_producer
            self._producer = self._producer_factory()
        self._closed = False

    def _build_default_producer(self) -> ProducerClient:
        """Construct a fresh confluent_kafka Producer bound to the configured broker."""

        from confluent_kafka import Producer

        return Producer(
            {
                "bootstrap.servers": self._config.bootstrap_servers,
                "client.id": self._config.client_id,
                "enable.idempotence": True,
                "acks": "all",
                "message.timeout.ms": int(self._config.delivery_timeout_seconds * 1000),
            }
        )

    def _reset_producer(self, *, force: bool = False) -> bool:
        """Replace a wedged producer instance when a factory is available.

        @param force: Bypass the readiness cooldown (used after an unconfirmed publish).
        @returns: True when a fresh producer was installed.
        """

        if self._closed or self._producer_factory is None:
            return False
        with self._lock:
            now = time.monotonic()
            if not force and (now - self._last_reset_at) < self._reset_cooldown_seconds:
                return False
            self._producer = self._producer_factory()
            self._last_reset_at = now
            return True

    def publish_raw_post(self, event: RawPostEvent) -> None:
        """Send one raw event and return only after broker confirmation."""

        self.publish_raw_posts((event,))

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Batch raw events and return the count confirmed by Kafka."""

        records: list[tuple[str, bytes, bytes]] = []
        for event in events:
            validate_raw_post(event)
            source = Source(event["source"])
            records.append((RAW_TOPIC_BY_SOURCE[source], f'{source}:{event["external_id"]}'.encode("utf-8"), _encode(event)))
        self._publish_records(records)
        return len(records)

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Send one poll outcome keyed by its source for ordered observations."""

        validate_source_health(event)
        self._publish_records([(SOURCE_HEALTH_TOPIC, event["source"].encode("utf-8"), _encode(event))])

    def is_ready(self, timeout: float = 1.0) -> bool:
        """Return whether the open producer can fetch Kafka cluster metadata.

        Recovers from a wedged librdkafka broker thread by rebuilding the producer once
        per cooldown window before reporting unavailable.
        """

        if self._closed:
            return False
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Kafka readiness timeout must be positive")
        try:
            self._producer.list_topics(timeout=timeout)
            return True
        except Exception:
            if not self._reset_producer():
                return False
            try:
                self._producer.list_topics(timeout=timeout)
            except Exception:
                return False
            return True

    def _publish_records(self, records: list[tuple[str, bytes, bytes]], *, allow_reset: bool = True) -> None:
        """Poll callbacks until all records are acknowledged or delivery is uncertain."""

        if self._closed:
            raise PublishError("Kafka publisher is closed")
        if not records:
            return
        pending = len(records)
        acknowledged = 0
        errors: list[str] = []

        def on_delivery(error: object | None, _message: object) -> None:
            """Track each SDK delivery result without logging record content."""

            nonlocal pending, acknowledged
            pending -= 1
            if error is not None:
                errors.append(str(error))
            else:
                acknowledged += 1

        deadline = time.monotonic() + self._config.delivery_timeout_seconds
        try:
            for topic, key, value in records:
                self._producer.produce(topic, key=key, value=value, on_delivery=on_delivery)
                self._producer.poll(0)
            while pending and time.monotonic() < deadline:
                self._producer.poll(min(0.2, max(0.0, deadline - time.monotonic())))
        except Exception as error:
            raise PublishError("Kafka could not enqueue or poll records", acknowledged_count=acknowledged) from error
        if pending:
            # A wedged librdkafka producer acknowledges zero records; recreate once and retry.
            if allow_reset and acknowledged == 0 and not errors and self._reset_producer(force=True):
                self._publish_records(records, allow_reset=False)
                return
            raise PublishError(f"Kafka delivery unconfirmed for {pending} record(s)", acknowledged_count=acknowledged)
        if errors:
            raise PublishError(f"Kafka rejected {len(errors)} record(s): {errors[0]}", acknowledged_count=acknowledged)

    def close(self) -> None:
        """Flush outstanding records and reject an incomplete shutdown."""

        if self._closed:
            return
        remaining = self._producer.flush(self._config.delivery_timeout_seconds)
        if remaining:
            raise PublishError(f"Kafka shutdown left {remaining} record(s) undelivered")
        self._closed = True


def _encode(event: RawPostEvent | SourceHealthEvent) -> bytes:
    """Serialize an already validated event as compact UTF-8 JSON."""

    return json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
