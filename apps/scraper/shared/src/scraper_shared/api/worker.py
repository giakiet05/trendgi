"""Execute bounded scraper commands and retain in-memory poll state."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol
from uuid import uuid7

from trend_contracts import Source
from trend_contracts.run_logs import MemoryRunLogSink, RunLogHandler

from scraper_shared.api.schemas import (
    PollCommand,
    PollErrorPayload,
    PollProgressPayload,
    PollResultPayload,
    PollSnapshot,
    PollState,
)
from scraper_shared.control import PollCancelled, PollControl
from scraper_shared.diagnostics import failure_scope
from scraper_shared.kafka import PublishError
from scraper_shared.outcomes import PollExecutionError, PollOutcome


class PollRunner(Protocol):
    """Describe a blocking scraper service executed by the background worker."""

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate and freeze source-specific targets and effective runtime options."""

    def run_poll(
        self, selected_targets: list[str] | None = None, output_root: Path | None = None,
        *, poll_id: str | None = None, command: PollCommand | None = None,
        progress: Callable[[dict[str, int]], None] | None = None,
    ) -> PollOutcome:
        """Execute selected targets and return counters or raise a safe failure."""


@dataclass(slots=True)
class PollRecord:
    """Store mutable execution state behind the immutable HTTP snapshots."""

    poll_id: str
    source: Source
    command_id: str
    command: PollCommand
    accepted_at: str
    control: PollControl = field(default_factory=PollControl)
    state: PollState = PollState.QUEUED
    started_at: str | None = None
    finished_at: str | None = None
    result: PollResultPayload | None = None
    error: PollErrorPayload | None = None
    progress: PollProgressPayload | None = None
    logs: MemoryRunLogSink = field(default_factory=MemoryRunLogSink)

    def snapshot(self) -> PollSnapshot:
        """Return a detached response model for the current poll state."""

        with self.control.condition:
            return self._snapshot()

    def _snapshot(self) -> PollSnapshot:
        """Copy metadata under the control lock to preserve snapshot ordering."""
        return PollSnapshot(
            poll_id=self.poll_id,
            command_id=self.command_id,
            source=self.source,
            state=PollState(self.control.state),
            snapshot_revision=self.control.revision,
            control_revision=self.control.control_revision,
            accepted_at=self.accepted_at,
            started_at=self.started_at,
            finished_at=self.finished_at,
            result=self.result,
            error=self.error,
            progress=self.progress.model_copy() if self.progress is not None else None,
        )


class CommandConflictError(ValueError):
    """Report reuse of a command identity with a different payload."""


class InvalidTargetError(ValueError):
    """Report invalid backend-supplied targets or runtime overrides."""


class PollQueueFullError(RuntimeError):
    """Report that the bounded worker queue cannot accept another command."""


class PollManagerNotReadyError(RuntimeError):
    """Report that the background worker is not accepting commands."""


class PollManager:
    """Run accepted scraper polls sequentially and retain recent status snapshots."""

    def __init__(
        self,
        service: PollRunner,
        logger: logging.Logger,
        *,
        source: Source,
        queue_size: int = 1,
        history_limit: int = 100,
    ) -> None:
        """Initialize a bounded queue and in-memory idempotency indexes."""

        if queue_size < 1 or history_limit < 1:
            raise ValueError("queue_size and history_limit must be positive")
        self._source = source
        self._service = service
        self._logger = logger
        self._queue: asyncio.Queue[PollRecord | None] = asyncio.Queue(maxsize=queue_size)
        self._records: dict[str, PollRecord] = {}
        self._command_to_poll: dict[str, str] = {}
        self._history_limit = history_limit
        self._worker: asyncio.Task[None] | None = None
        self._accepting = False

    @property
    def is_running(self) -> bool:
        """Return whether the background worker is alive and accepting commands."""

        return self._accepting and self._worker is not None and not self._worker.done()

    async def start(self) -> None:
        """Start the single background worker once."""

        if self._worker is not None:
            raise RuntimeError("Poll manager has already been started")
        self._accepting = True
        self._worker = asyncio.create_task(self._run(), name=f"{self._source}-poll-worker")

    async def stop(self) -> None:
        """Stop accepting work and drain accepted commands before shutdown."""

        self._accepting = False
        for record in self._records.values():
            record.control.shutdown()
        if self._worker is None:
            return
        await self._queue.put(None)
        await self._worker
        self._worker = None

    def submit(self, command: PollCommand) -> tuple[PollRecord, bool]:
        """Accept one command or return its existing idempotent poll record."""

        if not self.is_running:
            raise PollManagerNotReadyError("Poll worker is not ready")
        try:
            command = self._service.prepare_command(command)
        except ValueError as error:
            raise InvalidTargetError(str(error)) from error
        existing_poll_id = self._command_to_poll.get(command.command_id)
        if existing_poll_id is not None:
            existing = self._records[existing_poll_id]
            if existing.command != command:
                raise CommandConflictError("command_id was already used with a different payload")
            return existing, False
        if self._queue.full():
            raise PollQueueFullError("Scraper poll queue is full")

        self._prune_history()
        record = PollRecord(
            poll_id=str(uuid7()),
            source=self._source,
            command_id=command.command_id,
            command=command,
            accepted_at=_utc_now(),
        )
        def log_transition() -> None:
            """Record lifecycle transitions with run identity and ordered snapshot revision."""
            self._logger.info("poll_state_changed", extra={"source": self._source, "poll_id": record.poll_id,
                              "state": record.control.state, "snapshot_revision": record.control.revision,
                              "control_revision": record.control.control_revision})

        record.control = PollControl(log_transition)
        self._records[record.poll_id] = record
        self._command_to_poll[record.command_id] = record.poll_id
        self._queue.put_nowait(record)
        return record, True

    def get(self, poll_id: str) -> PollRecord | None:
        """Return a retained poll record or null when it is unknown or expired."""

        return self._records.get(poll_id)

    def _prune_history(self) -> None:
        """Drop the oldest terminal records before the bounded history grows."""

        overflow = len(self._records) - self._history_limit + 1
        if overflow <= 0:
            return
        terminal = {"COMPLETED", "FAILED", "CANCELLED"}
        for poll_id, record in list(self._records.items()):
            if overflow <= 0:
                break
            if record.control.state not in terminal:
                continue
            self._records.pop(poll_id)
            self._command_to_poll.pop(record.command_id, None)
            overflow -= 1

    async def _run(self) -> None:
        """Consume queued records and isolate blocking collection in a worker thread."""

        while True:
            record = await self._queue.get()
            try:
                if record is None:
                    return
                record.state = PollState.RUNNING
                run_log = self._attach_run_log(record)

                def update_progress(values: dict[str, int], current: PollRecord = record) -> None:
                    """Copy confirmed counters under the same lock used by HTTP snapshots."""

                    with current.control.condition:
                        if current.control.state not in {"COMPLETED", "FAILED", "CANCELLED"}:
                            current.progress = PollProgressPayload(**values)
                            current.control.revision += 1

                try:
                    def execute(current: PollRecord = record) -> PollOutcome:
                        """Bind control on the blocking runner thread and honor queued cancellation."""
                        with current.control.bind():
                            with current.control.condition:
                                current.control.start()
                                current.started_at = _utc_now()
                            with failure_scope(self._source, "poll", poll_id=current.poll_id):
                                return self._service.run_poll(None, None, poll_id=current.poll_id,
                                                              command=current.command, progress=update_progress)

                    result = await asyncio.to_thread(execute)
                except PollCancelled:
                    record.finished_at = _utc_now()
                    record.state = PollState.CANCELLED
                    record.control.finish("CANCELLED")
                except PollExecutionError as error:
                    self._fail(record, error.code, str(error), error, error.outcome)
                except PublishError as error:
                    self._fail(record, "PUBLISH_FAILED", str(error), error)
                except (OSError, ValueError) as error:
                    self._fail(record, "POLL_FAILED", str(error), error)
                except Exception as error:
                    self._fail(record, "INTERNAL_ERROR", "Unexpected poll failure", error)
                else:
                    self._complete(record, result)
                self._detach_run_log(run_log)
            finally:
                self._queue.task_done()

    def _attach_run_log(self, record: PollRecord) -> RunLogHandler:
        """Capture the poll's INFO+ log lines in its record for the server to pull (ADR-0021).

        Polls run one at a time, but other polls may log while queued, so lines
        tagged with another poll ID are filtered out.

        Args:
            record: Poll about to run.

        Returns:
            The attached handler.
        """

        handler = RunLogHandler(record.logs, {"poll_id": record.poll_id}, batch_size=1)
        handler.addFilter(lambda item: getattr(item, "poll_id", None) in (None, record.poll_id))
        self._logger.addHandler(handler)
        return handler

    def _detach_run_log(self, handler: RunLogHandler) -> None:
        """Remove and close a poll's run log handler after its final line.

        Args:
            handler: Handler from `_attach_run_log`.
        """

        self._logger.removeHandler(handler)
        handler.close()

    def _complete(self, record: PollRecord, result: PollOutcome) -> None:
        """Store a successful command completion separately from source health."""

        record.control.finish("COMPLETED")
        record.state = PollState.COMPLETED
        record.finished_at = _utc_now()
        record.result = _result_payload(result)

    def _fail(self, record: PollRecord, code: str, message: str, error: Exception, outcome: PollOutcome | None = None) -> None:
        """Store a sanitized failure and emit its traceback to structured logs."""

        record.control.finish("FAILED")
        record.state = PollState.FAILED
        record.finished_at = _utc_now()
        record.error = PollErrorPayload(code=code, message=message)
        if outcome is not None:
            record.result = _result_payload(outcome)
        self._logger.error(
            "poll_failed",
            exc_info=(type(error), error, error.__traceback__),
            extra={
                "source": self._source,
                "poll_id": record.poll_id,
                "target_id": None,
                "error_code": code,
                "item_count": outcome.items_published if outcome is not None else None,
            },
        )


def _result_payload(outcome: PollOutcome) -> PollResultPayload:
    """Copy an outcome's counters; optional fields are absent for sources that do not report them."""

    targets = getattr(outcome, "targets", None) or []
    media = getattr(outcome, "media_counts", None) or {}
    return PollResultPayload(
        health_status=outcome.status, targets_requested=outcome.targets_requested,
        targets_failed=outcome.targets_failed, items_published=outcome.items_published,
        targets_not_attempted=sum(target["state"] == "NOT_ATTEMPTED" for target in targets),
        rate_limit_pauses=getattr(outcome, "rate_limit_pauses", 0), targets=targets,
        **{key: value for key, value in media.items() if key != "items_published"},
    )


def _utc_now() -> str:
    """Return the current UTC time in the project's canonical representation."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
