"""Unit tests for the shared run log handler and its JobManager wiring."""

from __future__ import annotations

import io
import logging
import threading
import time
import unittest
from typing import Any
from uuid import uuid7

from trend_contracts.run_logs import MemoryRunLogSink, RunLogHandler
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.worker.jobs import JobManager
from trend_processor.worker.schemas import JobCommand, JobInput, JobState, JobStep

OFFSETS = [{"topic": "raw-news", "partition": 0, "start_offset": 0, "end_offset": 3}]


class FailingSink:
    """Sink whose writes always fail."""

    def write(self, entries: list[dict[str, Any]]) -> None:
        """Raise like an unreachable database."""

        raise ConnectionError("mongo down")


class Clock:
    """Manually advanced monotonic clock."""

    def __init__(self) -> None:
        """Start at zero."""

        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time."""

        return self.now


def record(level: int, message: str, **extra: object) -> logging.LogRecord:
    """Build a log record with `extra=` fields."""

    item = logging.LogRecord("trend_processor.test", level, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(item, key, value)
    return item


class RunLogHandlerTests(unittest.TestCase):
    """Batching, context, line limit and sink failures."""

    def test_batches_by_size_and_age_and_flushes_on_close(self) -> None:
        """Lines reach the sink in batches, after the age limit, and on close."""

        sink, clock = MemoryRunLogSink(), Clock()
        handler = RunLogHandler(sink, {"run_id": "r1", "step": "EMBED_DOCUMENTS"}, batch_size=3, flush_seconds=2, clock=clock)
        handler.handle(record(logging.INFO, "a"))
        handler.handle(record(logging.INFO, "b"))
        self.assertEqual(len(sink), 0)
        handler.handle(record(logging.INFO, "c"))
        self.assertEqual(len(sink), 3)
        handler.handle(record(logging.INFO, "d"))
        clock.now = 2.5
        handler.handle(record(logging.INFO, "e"))
        self.assertEqual(len(sink), 5)
        handler.handle(record(logging.INFO, "f"))
        handler.close()
        self.assertEqual([e["message"] for e in sink.read()], list("abcdef"))
        self.assertEqual([e["seq"] for e in sink.read(after=4)], [5, 6])

    def test_entry_carries_context_fields_and_exception(self) -> None:
        """Context, extra fields and the stack trace are stored; standard attributes are not."""

        sink = MemoryRunLogSink()
        handler = RunLogHandler(sink, {"run_id": "r1", "step": "ANALYZE_TOPICS", "attempt": 2})
        try:
            raise ValueError("boom")
        except ValueError:
            import sys
            failing = record(logging.ERROR, "step %s failed", counts={"topics": 3}, reason="LLM")
            failing.args = ("ANALYZE_TOPICS",)
            failing.exc_info = sys.exc_info()
        handler.handle(failing)
        handler.close()
        entry = sink.read()[0]
        self.assertEqual((entry["run_id"], entry["step"], entry["attempt"]), ("r1", "ANALYZE_TOPICS", 2))
        self.assertEqual((entry["level"], entry["message"]), ("ERROR", "step ANALYZE_TOPICS failed"))
        self.assertEqual(entry["fields"], {"counts": {"topics": 3}, "reason": "LLM"})
        self.assertIn("ValueError: boom", entry["exception"])
        self.assertEqual(entry["at"].tzinfo is not None, True)

    def test_limit_drops_info_keeps_warnings_and_reports(self) -> None:
        """Past the limit, INFO is dropped, WARNING kept, and one closing line says how many were dropped."""

        sink = MemoryRunLogSink()
        handler = RunLogHandler(sink, {"run_id": "r1"}, limit=5, used=3, batch_size=100)
        for index in range(4):
            handler.handle(record(logging.INFO, f"info {index}"))
        handler.handle(record(logging.WARNING, "warn"))
        handler.close()
        messages = [e["message"] for e in sink.read()]
        self.assertEqual(messages[:3], ["info 0", "info 1", "warn"])
        self.assertIn("2 lines dropped", messages[3])
        self.assertEqual(len(messages), 4)

    def test_warnings_stop_at_twice_the_limit(self) -> None:
        """Even warnings stop at the hard limit so a log loop cannot fill the database."""

        sink = MemoryRunLogSink()
        handler = RunLogHandler(sink, {"run_id": "r1"}, limit=2, batch_size=100)
        for _ in range(10):
            handler.handle(record(logging.WARNING, "w"))
        handler.close()
        self.assertEqual(len(sink), 5)

    def test_sink_failure_is_counted_not_raised(self) -> None:
        """A failing sink never raises into the run; lost lines are reported on the fallback stream."""

        stream = io.StringIO()
        handler = RunLogHandler(FailingSink(), {"run_id": "r1"}, batch_size=2, fallback=stream)
        for _ in range(3):
            handler.handle(record(logging.INFO, "x"))
        handler.close()
        self.assertEqual(handler.lost, 3)
        self.assertIn('"lost_total":3', stream.getvalue())

    def test_below_info_is_ignored(self) -> None:
        """DEBUG lines are never stored."""

        sink = MemoryRunLogSink()
        logger = logging.getLogger("trend_processor.test.debug")
        logger.setLevel(logging.DEBUG)
        handler = RunLogHandler(sink, {"run_id": "r1"})
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        logger.debug("hidden")
        logger.info("shown")
        handler.close()
        self.assertEqual([e["message"] for e in sink.read()], ["shown"])

    def test_rejects_bad_settings(self) -> None:
        """Non-positive sizes are rejected."""

        with self.assertRaises(ValueError):
            RunLogHandler(MemoryRunLogSink(), {}, limit=0)


class LoggingStep:
    """Step that logs from the job thread and another thread, then optionally fails."""

    def __init__(self, fail: bool = False) -> None:
        """Choose whether the step fails."""

        self.fail = fail

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Log a few lines and finish."""

        log = logging.getLogger("trend_processor.steps.fake")
        log.info("batch done", extra={"counts": {"items": 10}})
        worker = threading.Thread(target=lambda: log.info("from pool thread"))
        worker.start()
        worker.join()
        if self.fail:
            raise StepError("MODAL_UNAVAILABLE", "encoder unreachable")
        return StepResult(counts={"items": 10}, output={"offsets": OFFSETS})


class JobManagerRunLogTests(unittest.TestCase):
    """The manager stores each job's lines under its run, step and attempt."""

    def setUp(self) -> None:
        """Let INFO records through the processor logger tree."""

        root = logging.getLogger("trend_processor")
        previous = root.level
        root.setLevel(logging.INFO)
        self.addCleanup(root.setLevel, previous)

    def run_job(self, step: LoggingStep, run_log) -> JobState:
        """Run one job to its end and return the terminal state."""

        manager = JobManager({s: step for s in JobStep}, "v1", idle_interval=0.05, run_log=run_log)
        manager.start()
        self.addCleanup(manager.stop, 5)
        job = JobCommand(job_id=str(uuid7()), run_id=str(uuid7()), step=JobStep.STORE_OBSERVATIONS, attempt_number=2,
                         input=JobInput(kind="INGEST", offsets=OFFSETS, parameters={}))
        manager.submit(job)
        deadline = time.monotonic() + 5
        while manager.get(job.job_id).state not in (JobState.COMPLETED, JobState.FAILED) and time.monotonic() < deadline:
            time.sleep(0.01)
        return manager.get(job.job_id).state

    def test_stores_job_lines_with_context_and_detaches(self) -> None:
        """Lines from the job (any thread) carry run context, the failure has a trace, and the handler is removed."""

        sink = MemoryRunLogSink()
        handlers: list[RunLogHandler] = []

        def build(command: JobCommand) -> RunLogHandler:
            handler = RunLogHandler(sink, {"run_id": command.run_id, "step": command.step.value, "attempt": command.attempt_number})
            handlers.append(handler)
            return handler

        self.assertEqual(self.run_job(LoggingStep(fail=True), build), JobState.FAILED)
        entries = sink.read()
        messages = [e["message"] for e in entries]
        self.assertEqual(messages, ["job started", "batch done", "from pool thread", "job failed"])
        self.assertTrue(all(e["step"] == "STORE_OBSERVATIONS" and e["attempt"] == 2 for e in entries))
        self.assertIn("encoder unreachable", entries[-1]["exception"])
        self.assertNotIn(handlers[0], logging.getLogger("trend_processor").handlers)

    def test_broken_run_log_does_not_fail_the_job(self) -> None:
        """A run log that cannot start leaves the job running with stdout logs only."""

        def build(command: JobCommand) -> RunLogHandler:
            raise ConnectionError("mongo down")

        self.assertEqual(self.run_job(LoggingStep(), build), JobState.COMPLETED)


if __name__ == "__main__":
    unittest.main()
