"""Exercise shared validation, Kafka acknowledgments, and operational logging."""

import io
import json
import logging
import threading
import unittest
from copy import deepcopy
from unittest.mock import patch
from uuid import uuid7

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import JsonFormatter, log_event
from scraper_shared.validation import validate_raw_post, validate_source_health
from trend_contracts import (
    RAW_POST_SCHEMA_VERSION,
    RAW_TOPIC_BY_SOURCE,
    SOURCE_HEALTH_SCHEMA_VERSION,
    SOURCE_HEALTH_TOPIC,
    ContentType,
    DiscoveryMethod,
    DiscoveryScope,
    HealthStatus,
    Source,
)


def raw_event() -> dict:
    """Create one complete RSS event with unobserved metrics left null."""

    return {
        "schema_version": RAW_POST_SCHEMA_VERSION,
        "event_id": "cba60c5e70f4475e80d0adc23da4e927",
        "source": Source.NEWS,
        "external_id": "https://example.vn/article",
        "content_type": ContentType.ARTICLE,
        "url": "https://example.vn/article",
        "published_at": None,
        "collected_at": "2026-10-22T09:00:00Z",
        "content": {"title": "News", "text": "Text", "tags": None, "language": "vi", "thumbnail_url": None, "media": None, "media_completeness": "UNKNOWN", "duration_seconds": None},
        "author": {"external_id": "example.vn", "username": None, "display_name": "Example", "followers": None, "verified": None},
        "metrics": None,
        "discovery": {
            "method": DiscoveryMethod.RSS,
            "scope": DiscoveryScope.SEED,
            "target": "https://example.vn/rss",
            "query": None,
        },
        "source_specific": {"rss": {"guid": None}},
    }


class FakeProducer:
    """Emulate queued records and callback results without a broker."""

    def __init__(self, *, failure: str | None = None, never_ack: bool = False) -> None:
        """Select successful, failed, or absent delivery callbacks."""

        self.records: list[tuple[str, bytes, bytes]] = []
        self.callbacks: list = []
        self.failure = failure
        self.never_ack = never_ack

    def produce(self, topic: str, *, key: bytes, value: bytes, on_delivery) -> None:
        """Capture the broker record and delay its delivery callback."""

        self.records.append((topic, key, value))
        self.callbacks.append(on_delivery)

    def poll(self, timeout: float) -> int:
        """Report queued delivery results unless configured to withhold them."""

        if not self.never_ack:
            while self.callbacks:
                self.callbacks.pop(0)(self.failure, object())
        return 0

    def flush(self, timeout: float) -> int:
        """Return the count of callbacks still outstanding."""

        self.poll(timeout)
        return len(self.callbacks)

    def list_topics(self, *, timeout: float) -> object:
        """Return fake metadata unless the producer is configured as unavailable."""

        if self.failure == "metadata unavailable":
            raise RuntimeError(self.failure)
        return object()


class ContractTests(unittest.TestCase):
    """Verify nullable observations and closed fields from the shared schema."""

    def test_news_event_with_missing_metrics_is_valid(self) -> None:
        """Keep unobserved publication time and engagement as null."""

        validate_raw_post(raw_event())

    def test_observed_zero_differs_from_missing_snapshot(self) -> None:
        """Allow a real zero but reject a snapshot with no observed counter."""

        event = raw_event()
        event["metrics"] = {"observed_at": event["collected_at"], "method": "public_web", **{name: None for name in ("views", "likes", "comments", "shares", "reposts", "quotes", "saves")}}
        with self.assertRaisesRegex(ValueError, "at least one observed"):
            validate_raw_post(event)
        event["metrics"]["comments"] = 0
        validate_raw_post(event)

    def test_rejects_wrong_enum_nested_field_and_naive_time(self) -> None:
        """Reject malformed values before the producer can enqueue them."""

        event = raw_event()
        event["source"] = ["news"]
        with self.assertRaises(ValueError):
            validate_raw_post(event)
        event = raw_event()
        event["author"]["followers"] = False
        with self.assertRaises(ValueError):
            validate_raw_post(event)
        event = raw_event()
        event["collected_at"] = "2026-10-22T09:00:00"
        with self.assertRaises(ValueError):
            validate_raw_post(event)
        event = raw_event()
        event["unexpected"] = "field"
        with self.assertRaises(ValueError):
            validate_raw_post(event)

    def test_health_requires_uuid7_and_utc_success_time(self) -> None:
        """Accept real poll observations and reject invented or future success."""

        health = {
            "schema_version": SOURCE_HEALTH_SCHEMA_VERSION,
            "event_id": str(uuid7()),
            "source": Source.NEWS,
            "observed_at": "2026-10-22T09:00:00Z",
            "status": HealthStatus.HEALTHY,
        }
        validate_source_health(health)
        health["schema_version"] = SOURCE_HEALTH_SCHEMA_VERSION + 1
        with self.assertRaisesRegex(ValueError, "health.schema_version"):
            validate_source_health(health)
        health["schema_version"] = SOURCE_HEALTH_SCHEMA_VERSION
        health["last_success_at"] = "2026-10-22T09:01:00Z"
        with self.assertRaises(ValueError):
            validate_source_health(health)


class PublisherTests(unittest.TestCase):
    """Verify topic routing and acknowledgment without running Kafka."""

    def setUp(self) -> None:
        """Provide a bounded publisher configuration for each test."""

        self.config = KafkaConfig("kafka:9092", "news-scraper", 0.01)

    def test_raw_and_health_routes_with_confirmed_delivery(self) -> None:
        """Route by source and retain serialized nulls after broker acknowledgment."""

        fake = FakeProducer()
        publisher = KafkaPublisher(self.config, fake)
        event = raw_event()
        self.assertEqual(publisher.publish_raw_posts([event, deepcopy(event)]), 2)
        self.assertEqual(fake.records[0][0:2], ("raw-news", b"news:https://example.vn/article"))
        payload = json.loads(fake.records[0][2])
        self.assertEqual(payload["source"], "news")
        self.assertIsNone(payload["metrics"])
        health = {
            "schema_version": SOURCE_HEALTH_SCHEMA_VERSION,
            "event_id": str(uuid7()),
            "source": Source.NEWS,
            "observed_at": event["collected_at"],
            "status": HealthStatus.HEALTHY,
        }
        publisher.publish_source_health(health)
        self.assertEqual(RAW_TOPIC_BY_SOURCE[Source.NEWS], "raw-news")
        self.assertEqual(fake.records[2][0:2], (SOURCE_HEALTH_TOPIC, b"news"))
        publisher.close()

    def test_rejected_delivery_and_missing_ack_are_failures(self) -> None:
        """Never count enqueueing alone as successful Kafka publication."""

        with self.assertRaises(PublishError):
            KafkaPublisher(self.config, FakeProducer(failure="broker rejected")).publish_raw_post(raw_event())
        with self.assertRaisesRegex(PublishError, "unconfirmed"):
            KafkaPublisher(self.config, FakeProducer(never_ack=True)).publish_raw_post(raw_event())

    def test_invalid_event_never_reaches_producer(self) -> None:
        """Stop schema errors before writing to Kafka's local queue."""

        fake = FakeProducer()
        event = raw_event()
        event["metrics"] = {"observed_at": event["collected_at"], "method": "public_web", **{name: None for name in ("views", "likes", "comments", "shares", "reposts", "quotes", "saves")}}
        with self.assertRaises(ValueError):
            KafkaPublisher(self.config, fake).publish_raw_post(event)
        self.assertEqual(fake.records, [])

    def test_readiness_requires_open_producer_metadata(self) -> None:
        """Report readiness only while Kafka metadata remains reachable."""

        ready = KafkaPublisher(self.config, FakeProducer())
        self.assertTrue(ready.is_ready())
        unavailable = KafkaPublisher(self.config, FakeProducer(failure="metadata unavailable"))
        self.assertFalse(unavailable.is_ready())
        ready.close()
        self.assertFalse(ready.is_ready())

    def test_is_ready_rebuilds_wedged_producer_and_respects_cooldown(self) -> None:
        """Recreate a failing producer on readiness check without thrashing during cooldown."""

        created = [FakeProducer(failure="metadata unavailable"), FakeProducer()]
        index = 0

        def factory() -> FakeProducer:
            nonlocal index
            producer = created[min(index, len(created) - 1)]
            index += 1
            return producer

        publisher = KafkaPublisher(self.config, producer_factory=factory, reset_cooldown_seconds=60.0)
        self.assertTrue(publisher.is_ready())
        self.assertEqual(index, 2)

        # A subsequent failure inside the cooldown window should not rebuild again.
        created[1].failure = "metadata unavailable"
        self.assertFalse(publisher.is_ready())
        self.assertEqual(index, 2)

    def test_publish_rebuilds_wedged_producer_and_retries_once_when_zero_acked(self) -> None:
        """Recreate the producer and succeed when the first producer acknowledges nothing."""

        first = FakeProducer(never_ack=True)
        second = FakeProducer()
        producers = iter([first, second])
        publisher = KafkaPublisher(
            KafkaConfig("kafka:9092", "tiktok-scraper", delivery_timeout_seconds=0.05),
            producer_factory=lambda: next(producers),
            retry_backoff_seconds=(0.0, 0.0),
        )
        count = publisher.publish_raw_posts([raw_event()])
        self.assertEqual(count, 1)
        self.assertEqual(len(first.records), 1)
        self.assertEqual(len(second.records), 1)

    def test_publish_retries_with_backoff_across_multiple_attempts(self) -> None:
        """Apply exponential backoff delays across retries before succeeding on the third attempt."""

        first = FakeProducer(never_ack=True)
        second = FakeProducer(never_ack=True)
        third = FakeProducer()
        producers = iter([first, second, third])
        publisher = KafkaPublisher(
            KafkaConfig("kafka:9092", "facebook-scraper", delivery_timeout_seconds=0.02),
            producer_factory=lambda: next(producers),
            retry_backoff_seconds=(2.0, 5.0),
        )
        with patch("scraper_shared.kafka.time.sleep") as sleep_mock:
            count = publisher.publish_raw_posts([raw_event()])
        self.assertEqual(count, 1)
        self.assertEqual([call.args[0] for call in sleep_mock.call_args_list], [2.0, 5.0])
        self.assertEqual((len(first.records), len(second.records), len(third.records)), (1, 1, 1))

    def test_publish_raises_when_rebuilt_producers_also_unconfirmed(self) -> None:
        """Stop after configured retry budget so publish does not loop indefinitely."""

        producers = iter([FakeProducer(never_ack=True), FakeProducer(never_ack=True), FakeProducer(never_ack=True)])
        publisher = KafkaPublisher(
            KafkaConfig("kafka:9092", "tiktok-scraper", delivery_timeout_seconds=0.02),
            producer_factory=lambda: next(producers),
            retry_backoff_seconds=(0.0, 0.0),
        )
        with self.assertRaisesRegex(PublishError, "unconfirmed for 1"):
            publisher.publish_raw_posts([raw_event()])

    def test_is_ready_does_not_reset_producer_during_in_flight_publish(self) -> None:
        """Prevent concurrent readiness failures from replacing a producer mid-publish."""

        publish_started = threading.Event()
        allow_ack = threading.Event()
        created_count = 0

        class SlowInFlightProducer(FakeProducer):
            """Hold delivery ack until released while failing metadata probes."""

            def poll(self, timeout: float) -> int:
                if self.callbacks:
                    publish_started.set()
                if allow_ack.is_set():
                    return super().poll(timeout)
                return 0

            def list_topics(self, *, timeout: float) -> object:
                raise RuntimeError("transient cross-node timeout")

        def factory() -> FakeProducer:
            nonlocal created_count
            created_count += 1
            return SlowInFlightProducer()

        publisher = KafkaPublisher(
            KafkaConfig("kafka:9092", "threads-scraper", delivery_timeout_seconds=1.0),
            producer_factory=factory,
            reset_cooldown_seconds=0.0,
            retry_backoff_seconds=(0.0,),
        )
        result: list[int] = []
        errors: list[Exception] = []

        def run_publish() -> None:
            try:
                result.append(publisher.publish_raw_posts([raw_event()]))
            except Exception as error:
                errors.append(error)

        worker = threading.Thread(target=run_publish)
        worker.start()
        self.assertTrue(publish_started.wait(timeout=1.0))
        # Concurrent readiness probe fails, but must not replace the active producer.
        self.assertFalse(publisher.is_ready(timeout=0.1))
        self.assertEqual(created_count, 1)
        allow_ack.set()
        worker.join(timeout=2.0)
        self.assertEqual(errors, [])
        self.assertEqual(result, [1])
        self.assertEqual(created_count, 1)


class LoggingTests(unittest.TestCase):
    """Verify bounded JSON output without content payloads."""

    def test_json_log_carries_poll_context(self) -> None:
        """Keep event metadata structured for later Docker or Loki search."""

        output = io.StringIO()
        handler = logging.StreamHandler(output)
        handler.setFormatter(JsonFormatter())
        logger = logging.getLogger("test.scraper.shared")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        try:
            log_event(logger, logging.INFO, "poll_completed", source="news", poll_id="poll-1", item_count=3)
        finally:
            logger.removeHandler(handler)
        record = json.loads(output.getvalue())
        self.assertEqual((record["source"], record["poll_id"], record["item_count"]), ("news", "poll-1", 3))
        self.assertNotIn("content", record)

    def test_json_log_embeds_exception_traceback(self) -> None:
        """Keep failure diagnostics inside one parseable structured log record."""

        output = io.StringIO()
        handler = logging.StreamHandler(output)
        handler.setFormatter(JsonFormatter())
        logger = logging.getLogger("test.scraper.exception")
        logger.addHandler(handler)
        logger.setLevel(logging.ERROR)
        try:
            try:
                raise RuntimeError("broker unavailable")
            except RuntimeError:
                logger.exception(
                    "poll_failed",
                    extra={"source": "news", "poll_id": "poll-1", "error_code": "PUBLISH_FAILED"},
                )
        finally:
            logger.removeHandler(handler)
        record = json.loads(output.getvalue())
        self.assertEqual(record["error_code"], "PUBLISH_FAILED")
        self.assertIn("RuntimeError: broker unavailable", record["exception"])

    def test_response_evidence_excludes_request_and_payload_fields(self) -> None:
        """Expose bounded response diagnostics while dropping sensitive extra fields."""

        record = logging.LogRecord("test.response", logging.INFO, "", 0, "target_response_observed", (), None)
        record.source = "tiktok"
        record.http_status = 200
        record.application_code = 0
        record.response_count = 1
        record.browsing_action_count = 2
        record.response_candidate_count = 15
        record.browsing_scroll_count = 3
        record.request_url = "https://fixture.invalid/?token=sentinel"
        record.raw_payload = {"secret": "sentinel"}
        formatted = JsonFormatter().format(record)
        parsed = json.loads(formatted)
        self.assertEqual((parsed["http_status"], parsed["application_code"], parsed["response_count"]), (200, 0, 1))
        self.assertEqual((parsed["browsing_action_count"], parsed["browsing_scroll_count"]), (2, 3))
        self.assertEqual(parsed["response_candidate_count"], 15)
        self.assertNotIn("sentinel", formatted)


if __name__ == "__main__":
    unittest.main()
