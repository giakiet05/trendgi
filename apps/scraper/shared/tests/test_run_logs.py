"""Poll log capture in the manager and the private logs endpoint (ADR-0021)."""

import asyncio
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.api.worker import PollManager
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import Source

TARGETS = [{"kind": "SEED", "target_key": "user", "display_name": "User"}]


class PollLogTests(unittest.IsolatedAsyncioTestCase):
    """Lines logged during a poll are kept on its record and served after a sequence number."""

    def setUp(self) -> None:
        """Use a dedicated logger that lets INFO through."""

        self.logger = logging.getLogger(f"test.run_logs.{uuid7()}")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

    async def run_poll(self, run) -> object:
        """Run one poll to its end with the given runner body and return its record."""

        runner = Mock()
        runner.prepare_command.side_effect = lambda command: command
        runner.run_poll.side_effect = run
        manager = PollManager(runner, self.logger, source=Source.THREADS)
        await manager.start()
        record, _created = manager.submit(PollCommand(command_id=str(uuid7()), targets=TARGETS))
        for _ in range(200):
            if record.snapshot().state in {"COMPLETED", "FAILED", "CANCELLED"}:
                break
            await asyncio.sleep(0.01)
        await manager.stop()
        return record

    async def test_failed_poll_keeps_target_lines_and_trace(self) -> None:
        """Target lines and the failure trace are captured; other polls' lines are not."""

        def run(*args, **kwargs):
            """Log like a collector, then fail."""
            self.logger.info("target_started", extra={"target_id": "user", "poll_id": kwargs["poll_id"]})
            self.logger.info("other poll line", extra={"poll_id": "someone-else"})
            self.logger.warning("challenge_required", extra={"target_id": "user", "error_code": "CHALLENGE_REQUIRED"})
            raise PollExecutionError("TARGETS_FAILED", "all targets failed")

        record = await self.run_poll(run)
        self.assertEqual(record.snapshot().state, "FAILED")
        everything = record.logs.read()
        self.assertEqual([e["seq"] for e in everything], list(range(1, len(everything) + 1)))
        self.assertIn("poll_state_changed", [e["message"] for e in everything])
        entries = [e for e in everything if e["message"] != "poll_state_changed"]
        self.assertEqual([e["message"] for e in entries], ["target_started", "challenge_required", "poll_failed"])
        self.assertEqual(entries[0]["fields"]["target_id"], "user")
        self.assertEqual(entries[1]["fields"]["error_code"], "CHALLENGE_REQUIRED")
        self.assertIn("all targets failed", entries[2]["exception"])
        self.assertEqual(self.logger.handlers, [])

    async def test_logs_endpoint_reads_after_sequence(self) -> None:
        """The endpoint returns lines after `after`, ISO times, 404 for unknown polls and 422 for bad ranges."""

        from fastapi import HTTPException
        from scraper_shared.api.routes import ApiRuntime, get_poll_logs

        def run(*args, **kwargs):
            """Log three lines and finish."""
            for index in range(3):
                self.logger.info(f"line {index}")
            return SimpleNamespace(status="HEALTHY", targets_requested=1, targets_failed=0, items_published=0)

        record = await self.run_poll(run)
        manager = Mock()
        manager.get.return_value = record
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(runtime=ApiRuntime(manager, None, Source.THREADS))))
        first = record.logs.read()[0]["seq"]
        lines = [e for e in record.logs.read() if e["message"].startswith("line")]
        body = await get_poll_logs(record.poll_id, request, after=lines[0]["seq"], limit=2)
        self.assertEqual([e["message"] for e in body["entries"]], ["line 1", "line 2"])
        self.assertEqual(first, 1)
        self.assertTrue(body["entries"][0]["at"].endswith("Z"))
        with self.assertRaises(HTTPException) as invalid:
            await get_poll_logs(record.poll_id, request, after=-1, limit=500)
        self.assertEqual(invalid.exception.status_code, 422)
        manager.get.return_value = None
        with self.assertRaises(HTTPException) as missing:
            await get_poll_logs(record.poll_id, request, after=0, limit=500)
        self.assertEqual(missing.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
