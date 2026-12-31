"""Accept, run and report Backend jobs one at a time (modelled on the scraper PollManager)."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

from trend_processor.memory import peak_memory_mb, reset_peak_memory
from trend_processor.steps.base import JobCancelled, StepContext, StepError, StepHandler
from trend_processor.worker.schemas import (
    ACTIVE_STATES,
    ControlCommand,
    JobCommand,
    JobError,
    JobResult,
    JobSnapshot,
    JobState,
    JobStep,
)

logger = logging.getLogger("trend_processor.worker")

_MAX_ERROR_CHARS = 500


class CommandConflictError(ValueError):
    """The job ID was already used with a different payload."""


class WorkerBusyError(RuntimeError):
    """Another job is queued or running; the worker runs one job at a time."""


class ControlConflictError(ValueError):
    """The control revision is stale or the job can no longer be cancelled."""


class WorkerNotReadyError(RuntimeError):
    """The worker is not accepting jobs (starting or shutting down)."""


def utc_now() -> str:
    """Return the current UTC time as ISO-8601 with a `Z` suffix."""

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class JobRecord:
    """Mutable execution state behind immutable snapshots; guarded by the manager lock."""

    command: JobCommand
    accepted_at: str
    state: JobState = JobState.QUEUED
    started_at: str | None = None
    finished_at: str | None = None
    progress: dict[str, int] | None = None
    result: JobResult | None = None
    error: JobError | None = None
    revision: int = 1
    control_revision: int = 0
    control_action: str | None = None

    def snapshot(self) -> JobSnapshot:
        """Return a detached snapshot of the current state."""

        return JobSnapshot(
            job_id=self.command.job_id, run_id=self.command.run_id, step=self.command.step,
            attempt_number=self.command.attempt_number, state=self.state, accepted_at=self.accepted_at,
            started_at=self.started_at, finished_at=self.finished_at,
            progress=dict(self.progress) if self.progress is not None else None,
            result=self.result, error=self.error, snapshot_revision=self.revision, control_revision=self.control_revision,
        )


class JobManager:
    """Run at most one job at a time on a dedicated thread, keeping bounded in-memory history.

    Job state lives only in memory: after a restart the Backend sees `404` and
    records the attempt as UNKNOWN, like a lost scraper poll.
    """

    def __init__(
        self,
        handlers: Mapping[JobStep, StepHandler],
        version: str,
        *,
        on_cancel: Callable[[str], None] = lambda _job_id: None,
        on_idle: Callable[[], None] = lambda: None,
        idle_interval: float = 5.0,
        history_limit: int = 100,
        clock: Callable[[], str] = utc_now,
        run_log: Callable[[JobCommand], logging.Handler | None] = lambda _command: None,
    ) -> None:
        """Configure the manager without starting its thread.

        Args:
            handlers: Handler per step.
            version: Preprocessing version reported in results.
            on_cancel: Stops in-flight work of a job (Spark job group cancellation).
            on_idle: Called periodically while idle (stops an unused Spark session).
            idle_interval: Seconds between idle callbacks.
            history_limit: Finished jobs kept for status queries.
            clock: ISO UTC time source.
            run_log: Builds the handler that stores the job's log lines for the dashboard;
                None (or a failure to build it) leaves logs on stdout only.

        Raises:
            ValueError: history_limit or idle_interval is not positive.
        """

        if history_limit < 1 or idle_interval <= 0:
            raise ValueError("history_limit and idle_interval must be positive")
        self._handlers = handlers
        self._version = version
        self._on_cancel = on_cancel
        self._on_idle = on_idle
        self._idle_interval = idle_interval
        self._history_limit = history_limit
        self._clock = clock
        self._run_log = run_log
        self._condition = threading.Condition()
        self._records: dict[str, JobRecord] = {}
        self._pending: JobRecord | None = None
        self._thread: threading.Thread | None = None
        self._accepting = False
        self._stopping = False

    @property
    def is_running(self) -> bool:
        """Return True while the worker thread accepts and runs jobs."""

        return self._accepting and self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the worker thread.

        Raises:
            RuntimeError: The manager was already started.
        """

        if self._thread is not None:
            raise RuntimeError("job manager already started")
        self._accepting = True
        self._thread = threading.Thread(target=self._loop, name="processor-job-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 60.0) -> None:
        """Stop accepting jobs, interrupt the running job and wait for the thread.

        Args:
            timeout: Seconds to wait for the running job to unwind.
        """

        with self._condition:
            self._accepting = False
            self._stopping = True
            running = [r for r in self._records.values() if r.state in (JobState.RUNNING, JobState.CANCEL_REQUESTED)]
            if self._pending is not None:
                self._finish(self._pending, JobState.FAILED, error=JobError(code="INTERRUPTED", message="The worker shut down before the job started."))
                self._pending = None
            self._condition.notify_all()
        for record in running:
            self._on_cancel(record.command.job_id)
        if self._thread is not None:
            self._thread.join(timeout)

    def submit(self, command: JobCommand) -> tuple[JobSnapshot, bool]:
        """Accept a new job or replay an identical one.

        Args:
            command: Job to run.

        Returns:
            Snapshot and True when newly accepted.

        Raises:
            WorkerNotReadyError: The worker is not running.
            CommandConflictError: The job ID was used with another payload.
            WorkerBusyError: Another job is active.
        """

        with self._condition:
            if not self.is_running:
                raise WorkerNotReadyError("the job worker is not ready")
            existing = self._records.get(command.job_id)
            if existing is not None:
                if existing.command != command:
                    raise CommandConflictError("job_id was already used with a different payload")
                return existing.snapshot(), False
            if any(record.state in ACTIVE_STATES for record in self._records.values()):
                raise WorkerBusyError("another job is queued or running")
            record = JobRecord(command=command, accepted_at=self._clock())
            self._records[command.job_id] = record
            self._prune()
            self._pending = record
            self._condition.notify_all()
            logger.info("job accepted", extra={"run_id": command.run_id, "step": command.step.value, "attempt": command.attempt_number})
            return record.snapshot(), True

    def get(self, job_id: str) -> JobSnapshot | None:
        """Return a job snapshot, or None when unknown (e.g. after a restart).

        Args:
            job_id: Job identity.

        Returns:
            Snapshot or None.
        """

        with self._condition:
            record = self._records.get(job_id)
            return record.snapshot() if record is not None else None

    def control(self, job_id: str, command: ControlCommand) -> JobSnapshot:
        """Apply an ordered cancel request.

        Args:
            job_id: Job to cancel.
            command: Cancel request with a strictly increasing revision.

        Returns:
            Snapshot after the request.

        Raises:
            KeyError: Unknown job.
            ControlConflictError: Stale revision or a job that already finished.
        """

        cancel_running = False
        with self._condition:
            record = self._records.get(job_id)
            if record is None:
                raise KeyError(job_id)
            if command.control_revision == record.control_revision and command.action == record.control_action:
                return record.snapshot()
            if command.control_revision <= record.control_revision or record.state not in ACTIVE_STATES:
                raise ControlConflictError("control revision or job state conflicts")
            record.control_revision, record.control_action = command.control_revision, command.action
            if record.state == JobState.QUEUED:
                self._pending = None
                self._finish(record, JobState.CANCELLED)
            else:
                cancel_running = record.state == JobState.RUNNING
                record.state = JobState.CANCEL_REQUESTED
                record.revision += 1
            snapshot = record.snapshot()
        if cancel_running:
            self._on_cancel(job_id)
        logger.info("job cancel requested", extra={"run_id": snapshot.run_id, "step": snapshot.step.value})
        return snapshot

    def _loop(self) -> None:
        """Run pending jobs; call the idle hook while waiting."""

        while True:
            with self._condition:
                if self._pending is None and not self._stopping:
                    self._condition.wait(self._idle_interval)
                if self._stopping:
                    return
                record, self._pending = self._pending, None
            if record is None:
                self._safe_idle()
                continue
            self._execute(record)

    def _execute(self, record: JobRecord) -> None:
        """Run one job with its run log attached and record its terminal outcome."""

        with self._condition:
            if record.state != JobState.QUEUED:
                return
            record.state, record.started_at = JobState.RUNNING, self._clock()
            record.revision += 1
        handler = self._attach_run_log(record.command)
        try:
            self._run_handler(record)
        finally:
            if handler is not None:
                logging.getLogger("trend_processor").removeHandler(handler)
                handler.close()
            from trend_processor.spark import release_process_memory

            release_process_memory()

    def _attach_run_log(self, command: JobCommand) -> logging.Handler | None:
        """Attach the job's run log handler to the processor logger tree.

        Only one job runs at a time, so every processor record logged while the
        handler is attached belongs to this job, whichever thread logged it.

        Args:
            command: Job about to run.

        Returns:
            The attached handler, or None when run logs are off or failed to start.
        """

        try:
            handler = self._run_log(command)
        except Exception:
            logger.warning("run log unavailable; logging to stdout only",
                           extra={"run_id": command.run_id, "step": command.step.value}, exc_info=True)
            return None
        if handler is not None:
            logging.getLogger("trend_processor").addHandler(handler)
        return handler

    def _run_handler(self, record: JobRecord) -> None:
        """Call the step handler and record the outcome; the job is already RUNNING."""

        command = record.command
        context = StepContext(
            job_id=command.job_id, run_id=command.run_id,
            is_cancelled=lambda: record.state == JobState.CANCEL_REQUESTED or self._stopping,
            report_progress=lambda counts: self._progress(record, counts),
        )
        log_context = {"run_id": command.run_id, "step": command.step.value, "attempt": command.attempt_number}
        logger.info("job started", extra=log_context)
        # Without a reset the number would be the peak of an earlier step, so it is left out.
        measured = reset_peak_memory()
        try:
            outcome = self._handlers[command.step](command.input, context)
        except Exception as error:
            log_context["peak_rss_mb"] = peak_memory_mb() if measured else None
            with self._condition:
                if self._stopping:
                    self._finish(record, JobState.FAILED, error=JobError(code="INTERRUPTED", message="The worker shut down during the job."))
                elif record.state == JobState.CANCEL_REQUESTED or isinstance(error, JobCancelled):
                    self._finish(record, JobState.CANCELLED)
                elif isinstance(error, StepError):
                    self._finish(record, JobState.FAILED, error=JobError(code=error.code, message=str(error)[:_MAX_ERROR_CHARS]))
                else:
                    self._finish(record, JobState.FAILED, error=JobError(code="STEP_FAILED", message=f"{type(error).__name__}: {error}"[:_MAX_ERROR_CHARS]))
                state, code = record.state, record.error.code if record.error else None
            if state == JobState.FAILED:
                logger.error("job failed", extra={**log_context, "error_type": type(error).__name__, "reason": code}, exc_info=True)
            else:
                logger.warning("job stopped", extra={**log_context, "reason": state.value})
            return
        log_context["peak_rss_mb"] = peak_memory_mb() if measured else None
        with self._condition:
            # Completed work wins over a late cancel request, like scraper polls.
            self._finish(
                record,
                JobState.COMPLETED,
                result=JobResult(
                    counts=outcome.counts,
                    output=outcome.output,
                    preprocessing_version=self._version,
                    peak_rss_mb=log_context["peak_rss_mb"],
                ),
            )
        logger.info("job completed", extra={**log_context, "counts": outcome.counts})

    def _progress(self, record: JobRecord, counts: dict[str, int]) -> None:
        """Publish intermediate counters."""

        with self._condition:
            record.progress = dict(counts)
            record.revision += 1

    def _finish(self, record: JobRecord, state: JobState, *, result: JobResult | None = None, error: JobError | None = None) -> None:
        """Set a terminal state; caller holds the lock."""

        record.state, record.finished_at, record.result, record.error = state, self._clock(), result, error
        record.revision += 1

    def _prune(self) -> None:
        """Drop the oldest finished jobs beyond the history limit; caller holds the lock."""

        finished = [job_id for job_id, r in self._records.items() if r.state not in ACTIVE_STATES]
        for job_id in finished[: max(0, len(self._records) - self._history_limit)]:
            del self._records[job_id]

    def _safe_idle(self) -> None:
        """Run the idle hook without letting its failure stop the worker."""

        try:
            self._on_idle()
        except Exception:
            logger.warning("idle hook failed", exc_info=True)
