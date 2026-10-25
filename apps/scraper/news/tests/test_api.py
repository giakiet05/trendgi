"""Verify the News scraper private command API and background poll manager."""

from __future__ import annotations

import asyncio
import logging
import threading
import unittest
from uuid import uuid4, uuid7

from pydantic import ValidationError
from trend_contracts import HealthStatus, Source

from news_scraper.api.app import app
from news_scraper.api.schemas import PollCommand, PollState
from news_scraper.api.worker import (
    CommandConflictError,
    InvalidTargetError,
    PollManager,
    PollQueueFullError,
)
from news_scraper.service import PollResult
from scraper_shared.kafka import PublishError


class FakeService:
    """Return a deterministic result without network or Kafka dependencies."""

    def __init__(self, error: Exception | None = None) -> None:
        """Select successful completion or one deterministic worker failure."""

        self.error = error
        self.calls: list[tuple[list[str] | None, str | None]] = []

    def run_poll(
        self,
        selected_publishers: list[str] | None = None,
        _output_root=None,
        *,
        poll_id: str | None = None,
    ) -> PollResult:
        """Capture the command and return a completed News poll result."""

        self.calls.append((selected_publishers, poll_id))
        if self.error is not None:
            raise self.error
        return PollResult(
            poll_id=poll_id or "missing",
            status=HealthStatus.DEGRADED,
            publishers_requested=len(selected_publishers or ["example"]),
            publishers_failed=0,
            feeds_discovered=1,
            feeds_collected=1,
            feed_failures=1,
            item_occurrences=2,
            items_published=1,
            output_dir=None,
        )


class BlockingService(FakeService):
    """Hold the active poll so bounded queue behavior can be observed."""

    def __init__(self) -> None:
        """Initialize worker coordination events."""

        super().__init__()
        self.started = threading.Event()
        self.release = threading.Event()

    def run_poll(
        self,
        selected_publishers: list[str] | None = None,
        output_root=None,
        *,
        poll_id: str | None = None,
    ) -> PollResult:
        """Block the active poll until the test releases the worker thread."""

        self.started.set()
        if not self.release.wait(timeout=1):
            raise TimeoutError("test did not release blocking poll")
        return super().run_poll(selected_publishers, output_root, poll_id=poll_id)


async def wait_for_terminal(manager: PollManager, poll_id: str) -> None:
    """Wait briefly for a background test poll to reach a terminal state."""

    while (record := manager.get(poll_id)) is not None and record.state not in {PollState.COMPLETED, PollState.FAILED}:
        await asyncio.sleep(0.001)


class CommandModelTests(unittest.TestCase):
    """Validate the strict command envelope accepted from the backend."""

    def test_requires_uuid7_unique_nonempty_targets_and_no_extra_fields(self) -> None:
        """Reject ambiguous command identities and target selections."""

        with self.assertRaises(ValidationError):
            PollCommand(command_id="not-a-uuid")
        with self.assertRaises(ValidationError):
            PollCommand(command_id=str(uuid4()))
        with self.assertRaises(ValidationError):
            PollCommand(command_id=str(uuid7()), targets=[])
        with self.assertRaises(ValidationError):
            PollCommand(command_id=str(uuid7()), targets=["example", "example"])
        with self.assertRaises(ValidationError):
            PollCommand(command_id=str(uuid7()), unexpected=True)

    def test_application_exposes_only_the_four_control_endpoints(self) -> None:
        """Keep the private HTTP surface limited to the agreed routes."""

        paths = set(app.openapi()["paths"])
        self.assertEqual(paths, {"/internal/polls", "/internal/polls/{poll_id}", "/healthz", "/readyz"})


class PollManagerTests(unittest.IsolatedAsyncioTestCase):
    """Verify sequential execution, idempotency, and terminal snapshots."""

    async def test_runs_command_in_background_and_exposes_final_result(self) -> None:
        """Return immediately from submission and retain the completed counters."""

        service = FakeService()
        manager = PollManager(service, {"example"}, logging.getLogger("test.news.api"), source=Source.NEWS)
        await manager.start()
        try:
            command = PollCommand(command_id=str(uuid7()), targets=["example"])
            record, created = manager.submit(command)
            self.assertTrue(created)
            await asyncio.wait_for(wait_for_terminal(manager, record.poll_id), timeout=1)
            snapshot = record.snapshot()
            self.assertEqual(snapshot.state, PollState.COMPLETED)
            self.assertEqual(snapshot.result.health_status, HealthStatus.DEGRADED)
            self.assertEqual(snapshot.result.items_published, 1)
            self.assertEqual(service.calls, [(["example"], record.poll_id)])
        finally:
            await manager.stop()

    async def test_replays_same_command_and_rejects_changed_payload(self) -> None:
        """Use command identity as the idempotency boundary across backend retries."""

        manager = PollManager(FakeService(), {"example", "other"}, logging.getLogger("test.news.api"), source=Source.NEWS)
        await manager.start()
        try:
            command_id = str(uuid7())
            first, created = manager.submit(PollCommand(command_id=command_id, targets=["example"]))
            replay, replay_created = manager.submit(PollCommand(command_id=command_id, targets=["example"]))
            self.assertTrue(created)
            self.assertFalse(replay_created)
            self.assertEqual(first.poll_id, replay.poll_id)
            with self.assertRaises(CommandConflictError):
                manager.submit(PollCommand(command_id=command_id, targets=["other"]))
        finally:
            await manager.stop()

    async def test_rejects_unknown_target_before_queueing(self) -> None:
        """Return a validation failure without starting a doomed collection."""

        manager = PollManager(FakeService(), {"example"}, logging.getLogger("test.news.api"), source=Source.NEWS)
        await manager.start()
        try:
            with self.assertRaises(InvalidTargetError):
                manager.submit(PollCommand(command_id=str(uuid7()), targets=["missing"]))
        finally:
            await manager.stop()

    async def test_publish_failure_becomes_failed_snapshot(self) -> None:
        """Keep the worker alive while exposing a stable Kafka failure code."""

        manager = PollManager(
            FakeService(PublishError("broker unavailable")),
            {"example"},
            logging.getLogger("test.news.api"),
            source=Source.NEWS,
        )
        await manager.start()
        try:
            record, _created = manager.submit(PollCommand(command_id=str(uuid7()), targets=["example"]))
            await asyncio.wait_for(wait_for_terminal(manager, record.poll_id), timeout=1)
            self.assertEqual(record.state, PollState.FAILED)
            self.assertEqual(record.error.code, "PUBLISH_FAILED")
            self.assertIsNone(record.result)
        finally:
            await manager.stop()

    async def test_rejects_command_when_active_and_pending_capacity_is_full(self) -> None:
        """Bound accepted work to one active poll and one pending poll."""

        service = BlockingService()
        manager = PollManager(service, {"example"}, logging.getLogger("test.news.api"), source=Source.NEWS)
        await manager.start()
        try:
            manager.submit(PollCommand(command_id=str(uuid7()), targets=["example"]))
            started = await asyncio.to_thread(service.started.wait, 1)
            self.assertTrue(started)
            manager.submit(PollCommand(command_id=str(uuid7()), targets=["example"]))
            with self.assertRaises(PollQueueFullError):
                manager.submit(PollCommand(command_id=str(uuid7()), targets=["example"]))
        finally:
            service.release.set()
            await manager.stop()


if __name__ == "__main__":
    unittest.main()
