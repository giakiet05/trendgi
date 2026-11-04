"""Verify confirmed delivery counts survive terminal worker failures."""

import logging
import asyncio
import threading
from types import SimpleNamespace
import unittest
from dataclasses import dataclass
from unittest.mock import Mock
from uuid import uuid7

from trend_contracts import HealthStatus, Source
from scraper_shared.api.commands import PollCommand
from scraper_shared.api.worker import PollManager
from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.outcomes import PollExecutionError, publish_poll
from test_shared import FakeProducer, raw_event


@dataclass
class Outcome:
    """Supply a typed outcome without importing a source-specific service."""

    items_published: int
    status: HealthStatus = HealthStatus.DEGRADED
    targets_requested: int = 3
    targets_failed: int = 2


class MixedProducer(FakeProducer):
    """Confirm the first record before rejecting, delaying, or failing the second."""

    def __init__(self, mode: str) -> None:
        """Select the failure path while preserving a successful first callback."""

        super().__init__()
        self.mode = mode

    def produce(self, topic, *, key, value, on_delivery) -> None:
        """Fail the second enqueue only when testing synchronous producer errors."""

        if self.mode == "enqueue" and self.records:
            raise BufferError("queue full")
        super().produce(topic, key=key, value=value, on_delivery=on_delivery)

    def poll(self, timeout: float) -> int:
        """Dispatch exactly the confirmed/error callbacks available in this mode."""

        if len(self.records) == 1 and self.callbacks:
            self.callbacks.pop(0)(None, object())
        elif self.mode == "rejected" and self.callbacks:
            self.callbacks.pop(0)("broker rejected record", object())
        return 0


class PublicationTests(unittest.TestCase):
    """Keep broker-confirmed counts separate from attempted or health records."""

    def test_partial_publisher_failures_count_only_confirmed_raw_records(self) -> None:
        """Cover callback rejection, unresolved delivery, and synchronous enqueue failure."""

        for mode in ("rejected", "pending", "enqueue"):
            with self.subTest(mode=mode):
                publisher = KafkaPublisher(KafkaConfig("broker", "review", 0.01), MixedProducer(mode))
                with self.assertRaises(PublishError) as caught:
                    publisher.publish_raw_posts([raw_event(), raw_event()])
                self.assertEqual(caught.exception.acknowledged_count, 1)

    def test_publication_errors_retain_only_confirmed_raw_counts(self) -> None:
        """Exclude pending raw records and health acknowledgments from item counts."""

        for stage, acknowledged in (("raw", 1), ("health", 2), ("health-empty", 0)):
            with self.subTest(stage=stage):
                publisher = Mock()
                publisher.publish_raw_posts.return_value = acknowledged
                failure = PublishError("unconfirmed", acknowledged_count=1)
                if stage == "raw":
                    publisher.publish_raw_posts.side_effect = failure
                else:
                    publisher.publish_source_health.side_effect = failure
                with self.assertRaises(PollExecutionError) as caught:
                    publish_poll(publisher, [], {}, Outcome)
                self.assertEqual(caught.exception.code, "PUBLISH_FAILED")
                self.assertEqual(caught.exception.outcome.items_published, acknowledged)
                self.assertEqual(caught.exception.outcome.status, HealthStatus.DEGRADED)
                if stage == "raw":
                    publisher.publish_source_health.assert_not_called()

    def test_success_returns_the_acknowledged_result(self) -> None:
        """Return the typed outcome only after both publications succeed."""

        publisher = Mock()
        publisher.publish_raw_posts.return_value = 7
        result = publish_poll(publisher, [], {}, Outcome)
        self.assertEqual(result.items_published, 7)
        publisher.publish_source_health.assert_called_once()


class WorkerOutcomeTests(unittest.IsolatedAsyncioTestCase):
    """Verify execution failure and retained progress coexist in API snapshots."""

    async def test_failed_snapshot_and_replay_preserve_outcome(self) -> None:
        """Retain failure code, counts, and health without executing a replay twice."""

        failure = PollExecutionError("The poll timed out.")
        failure.code = "POLL_TIMEOUT"
        failure.outcome = Outcome(4)
        runner = Mock()
        runner.prepare_command.side_effect = lambda command: command
        runner.run_poll.side_effect = failure
        manager = PollManager(runner, logging.getLogger("test.outcomes"), source=Source.THREADS)
        command = PollCommand(command_id=str(uuid7()), targets=[{"kind": "SEED", "target_key": "example", "display_name": "Example"}])
        await manager.start()
        try:
            record, created = manager.submit(command)
            await manager._queue.join()
            snapshot = record.snapshot().model_dump(mode="json")
            self.assertTrue(created)
            self.assertEqual(snapshot["state"], "FAILED")
            self.assertEqual(snapshot["error"]["code"], "POLL_TIMEOUT")
            self.assertEqual({key: snapshot["result"][key] for key in ("health_status", "targets_requested", "targets_failed", "items_published")}, {"health_status": "DEGRADED", "targets_requested": 3, "targets_failed": 2, "items_published": 4})
            self.assertIsNone(snapshot["result"]["media_stored"])
            replay, created = manager.submit(command)
            self.assertFalse(created)
            self.assertEqual(replay.snapshot(), record.snapshot())
            runner.run_poll.assert_called_once()
        finally:
            await manager.stop()


class MediaWorkerProgressTests(unittest.IsolatedAsyncioTestCase):
    """Verify image progress is exposed before terminal source health exists."""

    async def test_progress_survives_completion_without_inventing_early_health(self) -> None:
        """Report live counts from the worker thread before completing the poll."""

        release = threading.Event()
        runner = Mock()
        runner.prepare_command.side_effect = lambda command: command
        counters = {"items_published": 2, "media_discovered": 3, "media_stored": 2,
                    "media_failed": 1, "media_bytes_stored": 100, "items_media_incomplete": 0}

        def execute(*args, progress=None, **kwargs):
            """Wait until the test has observed the active progress snapshot."""

            progress(counters)
            if not release.wait(5):
                raise RuntimeError("Test did not release worker")
            return SimpleNamespace(status=HealthStatus.DEGRADED, targets_requested=1,
                                   targets_failed=0, items_published=2, media_counts=counters)

        runner.run_poll.side_effect = execute
        manager = PollManager(runner, logging.getLogger("test.media-progress"), source=Source.THREADS)
        await manager.start()
        try:
            record, _ = manager.submit(PollCommand(command_id=str(uuid7()), targets=[{"kind": "SEED", "target_key": "example", "display_name": "Example"}]))
            deadline = asyncio.get_running_loop().time() + 2
            while record.progress is None and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.001)
            snapshot = record.snapshot()
            self.assertEqual(snapshot.state, "RUNNING")
            self.assertIsNone(snapshot.result)
            self.assertEqual(snapshot.progress.media_failed, 1)
            release.set()
            await manager._queue.join()
            self.assertEqual(record.snapshot().result.media_stored, 2)
            self.assertEqual(record.snapshot().state, "COMPLETED")
        finally:
            release.set()
            await manager.stop()
