"""Exercise cooperative lifecycle ordering and pause budgets without external I/O."""

import asyncio
import logging
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.api.worker import PollManager
from scraper_shared.control import (
    ControlConflict,
    PollCancelled,
    PollControl,
    checkpoint,
    controlled_sleep,
)
from trend_contracts import Source


class ControlTests(unittest.TestCase):
    """Verify state transitions, parked owners, replay, and cancellation priority."""

    def test_revisions_and_transitions(self) -> None:
        """Reject queued pause, stale actions, early resume and terminal actions."""
        control = PollControl()
        with self.assertRaises(ControlConflict):
            control.request("pause", 1)
        control.start()
        control.request("pause", 1)
        revision = control.revision
        control.request("pause", 1)
        self.assertEqual(control.revision, revision)
        for action, seq in [("resume", 2), ("cancel", 1), ("pause", 3)]:
            with self.assertRaises(ControlConflict):
                control.request(action, seq)
        control.request("cancel", 2)
        with self.assertRaises(PollCancelled):
            control.checkpoint()
        control.finish("CANCELLED")
        control.request("cancel", 2)
        with self.assertRaises(ControlConflict):
            control.request("pause", 3)

    def test_pause_resume_preserves_owner(self) -> None:
        """The same owner returns from its checkpoint with accumulated pause time."""
        control = PollControl()
        clock = [100.0]
        with patch("time.monotonic", side_effect=lambda: clock[0]), control.bind():
            control.start()
            control.request("pause", 1)
            thread = threading.Thread(target=lambda: self.resume(control, clock))
            thread.start()
            checkpoint()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(control.paused_seconds, 3600)
            self.assertEqual(control.state, "RUNNING")

    def resume(self, control: PollControl, clock: list[float]) -> None:
        """Wait for owner acknowledgment, advance fake wall time, and resume."""
        with control.condition:
            self.assertTrue(control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2))
            clock[0] += 3600
            control.request("resume", 2)

    def test_newer_cancel_can_supersede_undelivered_pause(self) -> None:
        """A durable newer intent need not deliver obsolete intermediate control first."""
        control = PollControl()
        control.start()
        control.request("cancel", 2)
        with self.assertRaises(PollCancelled):
            control.checkpoint()
        with self.assertRaises(ControlConflict):
            control.request("pause", 1)

    def test_buffer_deadlines_shift_after_pause(self) -> None:
        """Batch-held poll and target deadlines keep their budgets across a long pause."""
        from scraper_shared.batches import PollBatches
        from test_shared import raw_event
        control = PollControl()
        clock = [100.0]
        archive, publisher = Mock(), Mock()
        archive.archive.return_value = 0
        publisher.publish_raw_posts.return_value = 1
        with patch("time.monotonic", side_effect=lambda: clock[0]), control.bind():
            control.start()
            batch = PollBatches(publisher, archive, 110.0)
            batch.target_deadline = 105.0
            batch.add(raw_event())
            control.request("pause", 1)
            thread = threading.Thread(target=lambda: self.resume(control, clock))
            thread.start()
            checkpoint()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            batch.flush()
        self.assertEqual(archive.archive.call_args.args[1], 3705.0)
        self.assertEqual(batch.counts.items_published, 1)

    def test_cancel_wakes_pause(self) -> None:
        """Cancellation wakes a parked owner and does not require resume."""
        control = PollControl()
        control.start()
        control.request("pause", 1)
        stopped = threading.Event()

        def owner() -> None:
            """Represent a collector parked at a safe point."""
            with control.bind():
                try:
                    checkpoint()
                except PollCancelled:
                    stopped.set()

        thread = threading.Thread(target=owner)
        thread.start()
        with control.condition:
            self.assertTrue(control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2))
        control.request("cancel", 2)
        self.assertTrue(stopped.wait(2))
        thread.join(2)

    def test_delay_is_interruptible_and_shutdown_wakes_it(self) -> None:
        """A long pacing delay exits promptly rather than delaying shutdown."""
        control = PollControl()
        control.start()
        entered, stopped = threading.Event(), threading.Event()

        def owner() -> None:
            """Wait on the condition without sleeping for the configured delay."""
            with control.bind():
                entered.set()
                try:
                    controlled_sleep(3600)
                except PollCancelled:
                    stopped.set()

        thread = threading.Thread(target=owner)
        thread.start()
        self.assertTrue(entered.wait(2))
        control.shutdown()
        self.assertTrue(stopped.wait(2))
        thread.join(2)

    def test_completion_can_win_a_late_cancel(self) -> None:
        """An already finished operation remains completed even if control raced it."""
        control = PollControl()
        control.start()
        control.request("cancel", 1)
        control.finish("COMPLETED")
        self.assertEqual(control.state, "COMPLETED")


class ManagerControlTests(unittest.IsolatedAsyncioTestCase):
    """Exercise execution-thread binding and shutdown through the real manager."""

    async def test_private_control_reports_pending_and_replays(self) -> None:
        """The HTTP handler accepts intent without claiming the owner has paused."""
        from types import SimpleNamespace

        from fastapi import HTTPException
        from scraper_shared.api.routes import ApiRuntime, control_poll
        from scraper_shared.api.schemas import ControlCommand
        from scraper_shared.api.worker import PollRecord
        command = PollCommand(command_id=str(uuid7()), targets=[{"kind":"SEED","target_key":"user","display_name":"User"}])
        record = PollRecord(str(uuid7()), Source.THREADS, command.command_id, command, "2026-11-09T00:00:00Z")
        record.control.start()
        manager = Mock()
        manager.get.return_value = record
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(runtime=ApiRuntime(manager,None,Source.THREADS))))
        action = ControlCommand(action="pause",control_revision=1)
        snapshot = await control_poll(record.poll_id,action,request)
        self.assertEqual(snapshot.state,"PAUSE_REQUESTED")
        replay = await control_poll(record.poll_id,action,request)
        self.assertEqual(replay.snapshot_revision,snapshot.snapshot_revision)
        with self.assertRaises(HTTPException) as conflict:
            await control_poll(record.poll_id,ControlCommand(action="resume",control_revision=2),request)
        self.assertEqual(conflict.exception.status_code,409)
        manager.get.return_value = None
        with self.assertRaises(HTTPException) as missing:
            await control_poll(record.poll_id,action,request)
        self.assertEqual(missing.exception.status_code,404)

    def test_control_schema_rejects_unsafe_shapes(self) -> None:
        """Reject unknown actions/fields, fractional or boolean revisions and zero."""
        from pydantic import ValidationError
        from scraper_shared.api.schemas import ControlCommand
        for values in [{"action":"stop","control_revision":1},{"action":"pause","control_revision":True},
                       {"action":"pause","control_revision":1.5},{"action":"pause","control_revision":0},
                       {"action":"pause","control_revision":1,"extra":True}]:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                ControlCommand(**values)

    async def test_cancelled_queue_never_calls_runner(self) -> None:
        """Cancellation accepted before scheduling prevents any collector invocation."""
        runner = Mock()
        runner.prepare_command.side_effect = lambda command: command
        manager = PollManager(runner, logging.getLogger("test.control"), source=Source.THREADS)
        await manager.start()
        record, _created = manager.submit(PollCommand(command_id=str(uuid7()), targets=[{"kind": "SEED", "target_key": "user", "display_name": "User"}]))
        record.control.request("cancel", 1)
        await manager.stop()
        runner.run_poll.assert_not_called()
        self.assertEqual(record.snapshot().state, "CANCELLED")
        self.assertIsNotNone(record.snapshot().finished_at)

    async def test_shutdown_of_paused_poll_does_not_hang(self) -> None:
        """Real manager shutdown wakes a paused execution and retains its snapshot."""
        entered = threading.Event()
        runner = Mock()
        runner.prepare_command.side_effect = lambda command: command

        def run(*args, **kwargs):
            """Expose repeated safe checkpoints on the execution owner thread."""
            entered.set()
            while True:
                checkpoint()
                controlled_sleep(0.01)

        runner.run_poll.side_effect = run
        manager = PollManager(runner, logging.getLogger("test.control"), source=Source.THREADS)
        await manager.start()
        record, _created = manager.submit(PollCommand(command_id=str(uuid7()), targets=[{"kind": "SEED", "target_key": "user", "display_name": "User"}]))
        self.assertTrue(await asyncio.to_thread(entered.wait, 2))
        record.control.request("pause", 1)
        await asyncio.to_thread(self.wait_paused, record.control)
        await asyncio.wait_for(manager.stop(), timeout=2)
        self.assertEqual(record.snapshot().state, "CANCELLED")

    def wait_paused(self, control: PollControl) -> None:
        """Wait for confirmed pause with a bounded synchronization deadline."""
        with control.condition:
            self.assertTrue(control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2))
