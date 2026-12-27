"""Unit tests for the job schemas, JobManager and private API functions."""

from __future__ import annotations

import json
import threading
import time
import unittest
from uuid import uuid4, uuid7

from pydantic import ValidationError
from trend_processor.config import LLMSettings
from trend_processor.steps.base import JobCancelled, StepContext, StepResult
from trend_processor.storage.kafka_offsets import resolve_offsets
from trend_processor.worker.api import (
    WorkerRuntime,
    control_job,
    get_job,
    get_offsets,
    get_watermarks,
    readiness,
    submit_job,
)
from trend_processor.worker.jobs import (
    CommandConflictError,
    ControlConflictError,
    JobManager,
    WorkerBusyError,
    WorkerNotReadyError,
)
from trend_processor.worker.schemas import (
    ControlCommand,
    JobCommand,
    JobInput,
    JobState,
    JobStep,
)

OFFSETS = [{"topic": "raw-news", "partition": 0, "start_offset": 0, "end_offset": 3}]
CRITERIA = {"sources": None, "last_seen_from": "2026-11-01T00:00:00Z", "last_seen_until": "2026-11-02T00:00:00Z"}


def command(step: JobStep = JobStep.STORE_OBSERVATIONS, kind: str = "INGEST", **input_fields) -> JobCommand:
    """Build a valid job command; defaults to an INGEST step with sealed offsets."""

    if not input_fields:
        input_fields = {"offsets": OFFSETS, "parameters": {}} if step != JobStep.SEAL_INPUT else {"previous_offsets": []}
    return JobCommand(job_id=str(uuid7()), run_id=str(uuid7()), step=step, attempt_number=1, input=JobInput(kind=kind, **input_fields))


class Gate:
    """Handler that blocks until released, records cancellation and can fail on demand."""

    def __init__(self, error: Exception | None = None, cooperative: bool = True) -> None:
        """Configure the handler outcome."""

        self.started = threading.Event()
        self.release = threading.Event()
        self.error = error
        self.cooperative = cooperative

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Signal start, publish progress, wait, then honour cancellation or fail."""

        context.report_progress({"records_read": 1})
        self.started.set()
        self.release.wait(5)
        if self.cooperative:
            context.checkpoint()
        if self.error:
            raise self.error
        return StepResult({"records_read": 3}, {"offsets": OFFSETS})


def wait_for(predicate, timeout: float = 5.0) -> None:
    """Poll until predicate() is true or fail."""

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not reached")


class SchemaTests(unittest.TestCase):
    """The job contract is closed and step-specific."""

    def test_step_inputs_are_exact(self) -> None:
        """Each step/kind pair accepts only its own input fields."""

        command(JobStep.SEAL_INPUT)
        command(JobStep.SEAL_INPUT, kind="REPROCESS", criteria=CRITERIA)
        command(JobStep.BUILD_DOCUMENTS, kind="REPROCESS", criteria=CRITERIA)
        invalid = [
            (JobStep.SEAL_INPUT, "INGEST", {"offsets": OFFSETS}),
            (JobStep.STORE_OBSERVATIONS, "INGEST", {"offsets": OFFSETS}),
            (JobStep.STORE_OBSERVATIONS, "REPROCESS", {"offsets": OFFSETS, "parameters": {}}),
            (JobStep.STORE_OBSERVATIONS, "INGEST", {"offsets": OFFSETS, "criteria": CRITERIA}),
            (JobStep.BUILD_DOCUMENTS, "INGEST", {"criteria": CRITERIA}),
        ]
        for step, kind, fields in invalid:
            with self.subTest(step=step, kind=kind), self.assertRaises(ValidationError):
                command(step, kind, **fields)

    def test_identities_ranges_and_unknown_fields(self) -> None:
        """Job IDs must be UUIDv7, ranges ordered, windows aware and fields closed."""

        base = json.loads(command().model_dump_json())
        for mutation in (
            {"job_id": str(uuid4())},
            {"job_id": str(uuid7()).upper()},
            {"run_id": "run-1"},
            {"attempt_number": 0},
            {"extra": 1},
            {"input": {"kind": "INGEST", "offsets": [{**OFFSETS[0], "end_offset": -1}]}},
            {"input": {"kind": "INGEST", "offsets": [{**OFFSETS[0], "start_offset": 5}]}},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(ValidationError):
                JobCommand.model_validate({**base, **mutation})
        with self.assertRaises(ValidationError):
            JobInput(kind="REPROCESS", criteria={**CRITERIA, "last_seen_from": "2026-11-01T00:00:00"})
        with self.assertRaises(ValidationError):
            ControlCommand.model_validate({"action": "pause", "control_revision": 1})


class JobManagerTests(unittest.TestCase):
    """One job at a time, idempotent submission, cancellation and failure mapping."""

    def manager(self, handler, **kwargs) -> JobManager:
        """Start a manager with the same handler for every step."""

        self.cancelled_groups: list[str] = []
        manager = JobManager({step: handler for step in JobStep}, "v1", on_cancel=self.cancelled_groups.append, idle_interval=0.05, **kwargs)
        manager.start()
        self.addCleanup(manager.stop, 5)
        return manager

    def test_completes_and_replays(self) -> None:
        """A completed job reports result and version; resubmission returns the same job."""

        gate = Gate()
        manager = self.manager(gate)
        job = command()
        snapshot, created = manager.submit(job)
        self.assertTrue(created)
        self.assertEqual(snapshot.state, JobState.QUEUED)
        gate.started.wait(5)
        self.assertEqual(manager.get(job.job_id).progress, {"records_read": 1})
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.COMPLETED)
        final = manager.get(job.job_id)
        self.assertEqual((final.result.counts, final.result.output, final.result.preprocessing_version), ({"records_read": 3}, {"offsets": OFFSETS}, "v1"))
        self.assertIsNotNone(final.finished_at)
        replay, created = manager.submit(job)
        self.assertFalse(created)
        self.assertEqual(replay.snapshot_revision, final.snapshot_revision)

    def test_conflict_and_busy(self) -> None:
        """A reused job ID with another payload conflicts; a second job is rejected while busy."""

        gate = Gate()
        manager = self.manager(gate)
        job = command()
        manager.submit(job)
        with self.assertRaises(CommandConflictError):
            manager.submit(job.model_copy(update={"attempt_number": 2}))
        with self.assertRaises(WorkerBusyError):
            manager.submit(command())
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.COMPLETED)
        self.assertTrue(manager.submit(command())[1])

    def test_cancel_running_job(self) -> None:
        """Cancelling a running job stops it at a checkpoint and targets its Spark group."""

        gate = Gate()
        manager = self.manager(gate)
        job = command()
        manager.submit(job)
        gate.started.wait(5)
        requested = manager.control(job.job_id, ControlCommand(action="cancel", control_revision=1))
        self.assertEqual(requested.state, JobState.CANCEL_REQUESTED)
        self.assertEqual(self.cancelled_groups, [job.job_id])
        self.assertEqual(manager.control(job.job_id, ControlCommand(action="cancel", control_revision=1)).control_revision, 1)
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.CANCELLED)
        with self.assertRaises(ControlConflictError):
            manager.control(job.job_id, ControlCommand(action="cancel", control_revision=2))
        with self.assertRaises(KeyError):
            manager.control(str(uuid7()), ControlCommand(action="cancel", control_revision=1))

    def test_spark_error_after_cancel_is_a_cancellation(self) -> None:
        """An error raised because Spark aborted the job group is reported as CANCELLED."""

        gate = Gate(error=RuntimeError("Job group cancelled"), cooperative=False)
        manager = self.manager(gate)
        job = command()
        manager.submit(job)
        gate.started.wait(5)
        manager.control(job.job_id, ControlCommand(action="cancel", control_revision=1))
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.CANCELLED)
        self.assertIsNone(manager.get(job.job_id).error)

    def test_late_cancel_loses_to_completion(self) -> None:
        """A handler that finishes without a checkpoint completes even after a cancel request."""

        gate = Gate(cooperative=False)
        manager = self.manager(gate)
        job = command()
        manager.submit(job)
        gate.started.wait(5)
        manager.control(job.job_id, ControlCommand(action="cancel", control_revision=1))
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.COMPLETED)

    def test_failure_is_bounded_and_coded(self) -> None:
        """A handler error becomes FAILED/STEP_FAILED with a bounded message."""

        gate = Gate(error=ValueError("x" * 2000))
        manager = self.manager(gate)
        job = command()
        manager.submit(job)
        gate.release.set()
        wait_for(lambda: manager.get(job.job_id).state == JobState.FAILED)
        error = manager.get(job.job_id).error
        self.assertEqual(error.code, "STEP_FAILED")
        self.assertLessEqual(len(error.message), 500)
        self.assertTrue(error.message.startswith("ValueError: "))

    def test_explicit_job_cancelled(self) -> None:
        """A handler raising JobCancelled ends CANCELLED."""

        def handler(_input, _context):
            raise JobCancelled()

        manager = self.manager(handler)
        job = command()
        manager.submit(job)
        wait_for(lambda: manager.get(job.job_id).state == JobState.CANCELLED)

    def test_shutdown_interrupts_running_job(self) -> None:
        """Stopping the worker fails the running job with INTERRUPTED and cancels its Spark group."""

        gate = Gate()
        manager = JobManager({step: gate for step in JobStep}, "v1", idle_interval=0.05, on_cancel=lambda job_id: gate.release.set())
        manager.start()
        job = command()
        manager.submit(job)
        gate.started.wait(5)
        manager.stop(5)
        snapshot = manager.get(job.job_id)
        self.assertEqual((snapshot.state, snapshot.error.code), (JobState.FAILED, "INTERRUPTED"))
        with self.assertRaises(WorkerNotReadyError):
            manager.submit(command())

    def test_idle_hook_runs_and_failures_do_not_stop_worker(self) -> None:
        """The idle hook fires while waiting; an exception in it is contained."""

        calls = []

        def idle():
            calls.append(1)
            raise RuntimeError("spark stop failed")

        manager = JobManager({step: Gate() for step in JobStep}, "v1", on_idle=idle, idle_interval=0.02)
        manager.start()
        self.addCleanup(manager.stop, 5)
        wait_for(lambda: len(calls) >= 2)
        self.assertTrue(manager.is_running)

    def test_history_is_bounded(self) -> None:
        """Only the newest finished jobs are kept."""

        manager = self.manager(lambda _i, _c: StepResult({}), history_limit=2)
        ids = []
        for _ in range(4):
            job = command()
            ids.append(job.job_id)
            manager.submit(job)
            wait_for(lambda: manager.get(job.job_id).state == JobState.COMPLETED)
        self.assertIsNone(manager.get(ids[0]))
        self.assertIsNotNone(manager.get(ids[-1]))


class ApiFunctionTests(unittest.TestCase):
    """HTTP status codes and error bodies of the private API."""

    def setUp(self) -> None:
        """Start a manager behind a runtime."""

        self.gate = Gate()
        self.manager = JobManager({step: self.gate for step in JobStep}, "v1", idle_interval=0.05)
        self.manager.start()
        self.addCleanup(self.manager.stop, 5)
        self.unavailable: list[str] = []
        self.runtime = WorkerRuntime(self.manager, "v1", lambda: list(self.unavailable), lambda: None)

    def body(self, response) -> dict:
        """Decode a JSONResponse body."""

        return json.loads(response.body)

    def test_status_codes(self) -> None:
        """202 new, 200 replay, 409 conflict/busy, 404 unknown, 409 stale control."""

        job = command()
        self.assertEqual(submit_job(self.runtime, job).status_code, 202)
        self.assertEqual(submit_job(self.runtime, job).status_code, 200)
        conflict = submit_job(self.runtime, job.model_copy(update={"attempt_number": 2}))
        self.assertEqual((conflict.status_code, self.body(conflict)["error"]["code"]), (409, "COMMAND_CONFLICT"))
        busy = submit_job(self.runtime, command())
        self.assertEqual((busy.status_code, self.body(busy)["error"]["code"]), (409, "WORKER_BUSY"))
        self.assertEqual(self.body(get_job(self.runtime, job.job_id))["job_id"], job.job_id)
        missing = get_job(self.runtime, str(uuid7()))
        self.assertEqual((missing.status_code, self.body(missing)["error"]["code"]), (404, "JOB_NOT_FOUND"))
        self.gate.started.wait(5)
        self.assertEqual(control_job(self.runtime, job.job_id, ControlCommand(action="cancel", control_revision=1)).status_code, 200)
        self.gate.release.set()
        wait_for(lambda: self.manager.get(job.job_id).state == JobState.CANCELLED)
        stale = control_job(self.runtime, job.job_id, ControlCommand(action="cancel", control_revision=2))
        self.assertEqual((stale.status_code, self.body(stale)["error"]["code"]), (409, "CONTROL_CONFLICT"))

    def test_readiness(self) -> None:
        """Ready only when the worker runs and dependencies respond."""

        ready = readiness(self.runtime)
        self.assertEqual((ready.status_code, self.body(ready)["preprocessing_version"]), (200, "v1"))
        self.unavailable.append("kafka")
        self.assertEqual(self.body(readiness(self.runtime))["unavailable"], ["kafka"])
        self.manager.stop(5)
        not_ready = readiness(self.runtime)
        self.assertEqual(not_ready.status_code, 503)
        self.assertIn("job_worker", self.body(not_ready)["unavailable"])
        self.assertEqual(submit_job(self.runtime, command()).status_code, 503)


class WatermarkApiTests(unittest.TestCase):
    """Watermarks are exposed sorted, and Kafka failures become 503."""

    def test_watermarks(self) -> None:
        """Partitions are listed in order; an exception maps to KAFKA_UNAVAILABLE."""

        manager = JobManager({}, "v1")
        marks = {("raw-news", 1): (5, 9), ("raw-news", 0): (0, 3)}
        body = json.loads(get_watermarks(WorkerRuntime(manager, "v1", list, lambda: None, lambda: marks)).body)
        self.assertEqual(body["partitions"], [{"topic": "raw-news", "partition": 0, "low": 0, "high": 3},
                                              {"topic": "raw-news", "partition": 1, "low": 5, "high": 9}])

        def broken() -> dict:
            raise RuntimeError("broker down")

        failure = get_watermarks(WorkerRuntime(manager, "v1", list, lambda: None, broken))
        self.assertEqual((failure.status_code, json.loads(failure.body)["error"]["code"]), (503, "KAFKA_UNAVAILABLE"))



class ModelsApiTests(unittest.TestCase):
    """The Backend reads the configured models to pin them per backtest series."""

    def test_split_models_are_described_without_secrets(self) -> None:
        """Each call names its provider and model; URLs and keys never leave the worker."""

        settings = LLMSettings.from_env({
            "LLM_PROVIDER": "split", "LLM_MODEL": "gpt-6-luna", "LLM_REASONING_EFFORT": "low", "LLM_MAX_OUTPUT_TOKENS": "1000",
            "LLM_TIMEOUT_SECONDS": "10", "LLM_REANALYZE_JACCARD": "0.7", "LLM_DECISION_PROVIDER": "openai_compat",
            "LLM_DECISION_BASE_URL": "https://example.test/v1", "LLM_DECISION_MODEL": "qwen", "LLM_RESPONSE_PROVIDER": "openai"})
        self.assertEqual(settings.describe(), {"decision_provider": "openai_compat", "decision_model": "qwen",
                                               "response_provider": "openai", "response_model": "gpt-6-luna"})


class OffsetApiTests(unittest.TestCase):
    """Read-point offsets: positions and times are accepted, bad input is 422, Kafka failures are 503."""

    def test_offsets(self) -> None:
        """Valid targets reach the runtime; invalid ones never do."""

        manager = JobManager({}, "v1")
        seen = []

        def offsets_at(target: object) -> dict:
            seen.append(target)
            return {("raw-news", 0): 7}

        runtime = WorkerRuntime(manager, "v1", list, lambda: None, lambda: {}, offsets_at)
        body = json.loads(get_offsets(runtime, "2026-11-01T00:00:00+07:00").body)
        self.assertEqual(body["partitions"], [{"topic": "raw-news", "partition": 0, "offset": 7}])
        self.assertEqual(json.loads(get_offsets(runtime, "earliest").body)["partitions"][0]["offset"], 7)
        self.assertEqual(seen[0].utcoffset().total_seconds(), 7 * 3600)
        self.assertEqual(seen[1], "earliest")
        self.assertEqual(get_offsets(runtime, "2026-11-01T00:00:00").status_code, 422)
        self.assertEqual(get_offsets(runtime, "soon").status_code, 422)
        self.assertEqual(len(seen), 2)

        def broken(target: object) -> dict:
            raise RuntimeError("broker down")

        failure = get_offsets(WorkerRuntime(manager, "v1", list, lambda: None, lambda: {}, broken), "latest")
        self.assertEqual(failure.status_code, 503)

    def test_resolve_offsets(self) -> None:
        """Kafka's -1 (nothing that recent) becomes the high watermark; answers are clamped into [low, high]."""

        marks = {("raw-news", 0): (10, 20), ("raw-news", 1): (0, 5), ("raw-news", 2): (3, 9)}
        self.assertEqual(resolve_offsets(marks, {("raw-news", 0): -1, ("raw-news", 1): 2, ("raw-news", 2): 1}),
                         {("raw-news", 0): 20, ("raw-news", 1): 2, ("raw-news", 2): 3})

if __name__ == "__main__":
    unittest.main()
