"""Unit tests for run lifecycle, offset planning, settings and batching helpers."""

from __future__ import annotations

import copy
import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.config import Settings
from trend_processor.execution.models import (
    OffsetRange,
    RunInProgressError,
    RunKind,
    RunNotFoundError,
    Step,
    StepOrderError,
)
from trend_processor.execution.service import ExecutionService
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.steps.seal_input import SealInputStep, plan_offset_ranges


class FakeRuns:
    """In-memory RunRepository mirroring the MongoDB lock semantics."""

    def __init__(self) -> None:
        """Start with no runs."""

        self.runs: dict[str, dict] = {}

    def _active_elsewhere(self, run_id: str) -> bool:
        """Return True when another run holds the lock."""

        return any(r.get("active") and r["_id"] != run_id for r in self.runs.values())

    def create(self, run: dict) -> None:
        """Insert a run unless another holds the lock."""

        if self._active_elsewhere(run["_id"]):
            raise RunInProgressError("busy")
        self.runs[run["_id"]] = copy.deepcopy(run)

    def get(self, run_id: str) -> dict:
        """Return a copy of a run."""

        if run_id not in self.runs:
            raise RunNotFoundError(run_id)
        return copy.deepcopy(self.runs[run_id])

    def acquire(self, run_id: str) -> None:
        """Re-take the lock for a failed run."""

        if self._active_elsewhere(run_id):
            raise RunInProgressError("busy")
        self.runs[run_id].update(active=True, status="RUNNING", finished_at=None)

    def update(self, run_id: str, fields: dict) -> None:
        """Set dotted fields."""

        for path, value in fields.items():
            node = self.runs[run_id]
            *parents, leaf = path.split(".")
            for key in parents:
                node = node.setdefault(key, {})
            node[leaf] = value

    def append_attempt(self, run_id: str, attempt: dict) -> None:
        """Append an attempt."""

        self.runs[run_id]["step_attempts"].append(dict(attempt))

    def finish_attempt(self, run_id: str, step: Step, attempt_number: int, fields: dict) -> None:
        """Update the matching attempt."""

        for attempt in self.runs[run_id]["step_attempts"]:
            if attempt["step"] == step.value and attempt["attempt_number"] == attempt_number:
                attempt.update(fields)

    def release(self, run_id: str, status: str, finished_at: datetime) -> None:
        """Set outcome and drop the lock."""

        self.runs[run_id].update(status=status, finished_at=finished_at)
        self.runs[run_id].pop("active", None)

    def last_completed_ranges(self, kind: RunKind) -> list[OffsetRange]:
        """Return ranges of the latest completed run of a kind."""

        done = [r for r in self.runs.values() if r["kind"] == kind.value and r["status"] == "COMPLETED"]
        if not done:
            return []
        latest = max(done, key=lambda r: r["finished_at"])
        return [OffsetRange.from_dict(value) for value in latest["input"]["offsets"]]


class FakeWatermarks:
    """Static Kafka watermarks."""

    def __init__(self, marks: dict) -> None:
        """Store watermarks."""

        self.marks = marks
        self.calls = 0

    def watermarks(self, topics: tuple[str, ...]) -> dict:
        """Return stored watermarks and count calls."""

        self.calls += 1
        return dict(self.marks)


class Clock:
    """Monotonic fake UTC clock."""

    def __init__(self) -> None:
        """Start at a fixed instant."""

        self.now = datetime(2026, 11, 11, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        """Advance one second per call."""

        self.now += timedelta(seconds=1)
        return self.now


class ExecutionServiceTests(unittest.TestCase):
    """Step ordering, idempotent replays, failure recording and the single-run lock."""

    def setUp(self) -> None:
        """Wire a service with recording handlers."""

        self.runs = FakeRuns()
        self.calls: list[str] = []
        self.fail_ingest = False

        def handler(step: Step):
            """Return a handler recording its call."""

            def run(run_doc: dict) -> dict:
                """Record the step and optionally fail INGEST."""

                self.calls.append(step.value)
                if step == Step.INGEST and self.fail_ingest:
                    raise RuntimeError("kafka unavailable")
                return {"step": len(self.calls)}
            return run

        ids = iter(f"run-{n}" for n in range(1, 100))
        self.service = ExecutionService(self.runs, {step: handler(step) for step in Step},
                                        clock=Clock(), id_factory=lambda: next(ids))

    def test_ingest_run_executes_all_steps_and_releases_lock(self) -> None:
        """A successful run completes every step once and frees the lock."""

        run_id = self.service.create_run(RunKind.INGEST, version="v1")
        run = self.service.execute(run_id)
        self.assertEqual(self.calls, ["SEAL_INPUT", "INGEST", "BUILD_DOCUMENTS"])
        self.assertEqual(run["status"], "COMPLETED")
        self.assertNotIn("active", run)
        self.assertEqual(set(run["counts"]), {"SEAL_INPUT", "INGEST", "BUILD_DOCUMENTS"})
        self.assertEqual(self.service.create_run(RunKind.INGEST, version="v1"), "run-2")

    def test_reprocess_skips_ingest_and_requires_criteria(self) -> None:
        """Reprocess runs only seal and build; criteria presence is validated."""

        with self.assertRaises(ValueError):
            self.service.create_run(RunKind.REPROCESS, version="v1")
        with self.assertRaises(ValueError):
            self.service.create_run(RunKind.INGEST, version="v1", criteria={})
        run_id = self.service.create_run(RunKind.REPROCESS, version="v1", criteria={"sources": None})
        self.service.execute(run_id)
        self.assertEqual(self.calls, ["SEAL_INPUT", "BUILD_DOCUMENTS"])
        with self.assertRaises(StepOrderError):
            self.service.run_step(run_id, Step.INGEST)

    def test_lock_rejects_second_run(self) -> None:
        """Only one run may be active."""

        self.service.create_run(RunKind.INGEST, version="v1")
        with self.assertRaises(RunInProgressError):
            self.service.create_run(RunKind.INGEST, version="v1")

    def test_step_order_and_completed_step_replay(self) -> None:
        """Steps cannot skip predecessors; a completed step returns recorded counts."""

        run_id = self.service.create_run(RunKind.INGEST, version="v1")
        with self.assertRaises(StepOrderError):
            self.service.run_step(run_id, Step.BUILD_DOCUMENTS)
        first = self.service.run_step(run_id, Step.SEAL_INPUT)
        again = self.service.run_step(run_id, Step.SEAL_INPUT)
        self.assertEqual(first, again)
        self.assertEqual(self.calls, ["SEAL_INPUT"])

    def test_failure_is_recorded_then_retry_resumes(self) -> None:
        """A failed step records its error, releases the lock and resumes on retry."""

        self.fail_ingest = True
        run_id = self.service.create_run(RunKind.INGEST, version="v1")
        with self.assertRaises(RuntimeError):
            self.service.execute(run_id)
        failed = self.runs.get(run_id)
        self.assertEqual(failed["status"], "FAILED")
        self.assertNotIn("active", failed)
        attempt = failed["step_attempts"][-1]
        self.assertEqual((attempt["step"], attempt["status"]), ("INGEST", "FAILED"))
        self.assertEqual(attempt["error"], {"type": "RuntimeError", "message": "kafka unavailable"})

        other = self.service.create_run(RunKind.INGEST, version="v1")
        with self.assertRaises(RunInProgressError):
            self.service.execute(run_id)
        self.runs.release(other, "FAILED", datetime.now(timezone.utc))

        self.fail_ingest = False
        run = self.service.execute(run_id)
        self.assertEqual(run["status"], "COMPLETED")
        ingest_attempts = [a for a in run["step_attempts"] if a["step"] == "INGEST"]
        self.assertEqual([a["attempt_number"] for a in ingest_attempts], [1, 2])
        self.assertEqual(self.calls.count("SEAL_INPUT"), 1)  # the retry resumed at INGEST without re-sealing

    def test_unknown_run(self) -> None:
        """Unknown run IDs raise RunNotFoundError."""

        with self.assertRaises(RunNotFoundError):
            self.service.execute("missing")


class SealInputTests(unittest.TestCase):
    """Offset planning and idempotent sealing."""

    def test_plan_continues_from_previous_run(self) -> None:
        """First run starts at low watermark; later runs continue from previous end."""

        marks = {("raw-news", 0): (0, 10), ("raw-news", 1): (5, 5), ("raw-tiktok", 0): (0, 7)}
        ranges, warnings = plan_offset_ranges(marks, [OffsetRange("raw-news", 0, 0, 4)])
        self.assertEqual(ranges, [OffsetRange("raw-news", 0, 4, 10), OffsetRange("raw-news", 1, 5, 5),
                                  OffsetRange("raw-tiktok", 0, 0, 7)])
        self.assertTrue(ranges[1].is_empty)
        self.assertEqual(warnings, {"expired_records": 0, "offset_resets": 0})

    def test_plan_counts_expired_and_reset_offsets(self) -> None:
        """Expired records are skipped and counted; a reset topic restarts at low."""

        marks = {("raw-news", 0): (100, 120), ("raw-news", 1): (0, 3)}
        previous = [OffsetRange("raw-news", 0, 0, 90), OffsetRange("raw-news", 1, 0, 50)]
        ranges, warnings = plan_offset_ranges(marks, previous)
        self.assertEqual(ranges, [OffsetRange("raw-news", 0, 100, 120), OffsetRange("raw-news", 1, 0, 3)])
        self.assertEqual(warnings, {"expired_records": 10, "offset_resets": 1})

    def test_sealed_run_is_never_resealed(self) -> None:
        """A second call reuses stored offsets even if watermarks moved."""

        runs = FakeRuns()
        watermarks = FakeWatermarks({("raw-news", 0): (0, 5)})
        step = SealInputStep(runs, watermarks, ("raw-news",), clock=Clock())
        runs.create({"_id": "r", "kind": "INGEST", "status": "RUNNING", "active": True,
                     "input": {"offsets": [], "criteria": None, "sealed_at": None}, "step_attempts": [], "counts": {}})
        first = step(runs.get("r"))
        watermarks.marks = {("raw-news", 0): (0, 50)}
        second = step(runs.get("r"))
        self.assertEqual(first["records_sealed"], 5)
        self.assertEqual(second["records_sealed"], 5)
        self.assertEqual(watermarks.calls, 1)
        self.assertEqual(runs.get("r")["input"]["offsets"],
                         [{"topic": "raw-news", "partition": 0, "start_offset": 0, "end_offset": 5}])


class HelperTests(unittest.TestCase):
    """Settings parsing and batching helpers."""

    def test_settings_require_connection_values(self) -> None:
        """Missing URIs fail without echoing values; defaults apply otherwise."""

        with self.assertRaisesRegex(ValueError, "PROCESSOR_MONGODB_URI"):
            Settings.from_env({"KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})
        settings = Settings.from_env({"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"})
        self.assertEqual(settings.raw_topics, ("raw-threads", "raw-tiktok", "raw-youtube", "raw-news"))
        self.assertEqual((settings.spark_master, settings.mongo.batch_size), ("local[*]", 500))
        with self.assertRaisesRegex(ValueError, "PROCESSOR_WRITE_BATCH_SIZE"):
            Settings.from_env({"PROCESSOR_MONGODB_URI": "m", "KAFKA_BOOTSTRAP_SERVERS": "k", "PROCESSOR_WRITE_BATCH_SIZE": "0"})

    def test_batching_helpers(self) -> None:
        """Chunks, counter merging and slice sizing behave at the edges."""

        self.assertEqual(list(chunked(range(5), 2)), [[0, 1], [2, 3], [4]])
        self.assertEqual(list(chunked([], 3)), [])
        self.assertEqual(merge_counts([{"b": 1, "a": 2}, {"a": 3}]), {"a": 5, "b": 1})
        self.assertEqual((slice_count(1, 8), slice_count(100, 4), slice_count(5, 0)), (1, 8, 2))


if __name__ == "__main__":
    unittest.main()
