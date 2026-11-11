"""Coordinate processing runs: creation, ordered step attempts and lock handling."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from uuid import uuid7

from trend_processor.execution.models import RunKind, RunStatus, STEPS_BY_KIND, Step, StepOrderError
from trend_processor.execution.ports import RunRepository, StepHandler

logger = logging.getLogger("trend_processor.execution")

_MAX_ERROR_CHARS = 500


class ExecutionService:
    """Create runs and execute their steps one attempt at a time.

    A step counts as done only after its handler returned, meaning its output
    was persisted. Re-requesting a completed step returns its recorded counts
    instead of executing it again. A failed step releases the module lock; a
    later retry of the same run re-acquires it.
    """

    def __init__(
        self,
        runs: RunRepository,
        handlers: Mapping[Step, StepHandler],
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        id_factory: Callable[[], str] = lambda: str(uuid7()),
        error_cause: Callable[[Exception], Exception] = lambda error: error,
    ) -> None:
        """Wire the service.

        Args:
            runs: Run persistence.
            handlers: Handler per step.
            clock: UTC time source.
            id_factory: Run ID generator.
            error_cause: Maps a caught exception to the cause to record and raise
                (e.g. a py4j error raised because of a termination signal).
        """

        self._runs = runs
        self._handlers = handlers
        self._clock = clock
        self._new_id = id_factory
        self._error_cause = error_cause

    def create_run(self, kind: RunKind, *, version: str, criteria: dict | None = None) -> str:
        """Create a run and take the module-wide lock.

        Args:
            kind: INGEST or REPROCESS.
            version: Preprocessing version the run builds.
            criteria: Reprocess selection (`sources`, `last_seen_from`, `last_seen_until`); None for ingest.

        Returns:
            New run ID.

        Raises:
            ValueError: Criteria presence does not match the run kind.
            RunInProgressError: Another run holds the lock.
        """

        if (kind == RunKind.REPROCESS) != (criteria is not None):
            raise ValueError("criteria are required for REPROCESS runs and forbidden for INGEST runs")
        now = self._clock()
        run_id = self._new_id()
        self._runs.create({
            "_id": run_id,
            "kind": kind.value,
            "status": RunStatus.RUNNING.value,
            "active": True,
            "preprocessing_version": version,
            "input": {"offsets": [], "criteria": criteria, "sealed_at": None},
            "step_attempts": [],
            "counts": {},
            "created_at": now,
            "updated_at": now,
            "finished_at": None,
        })
        logger.info("processing run created", extra={"run_id": run_id, "step": kind.value})
        return run_id

    def run_step(self, run_id: str, step: Step) -> dict:
        """Execute one step attempt of a run.

        Args:
            run_id: Run to advance.
            step: Step to execute.

        Returns:
            Counters recorded for the step.

        Raises:
            StepOrderError: Step not part of the run kind or predecessors incomplete.
            RunNotFoundError: Unknown run.
            RunInProgressError: Retrying while another run holds the lock.
            Exception: Any handler failure, after it is recorded on the run.
        """

        run = self._runs.get(run_id)
        steps = STEPS_BY_KIND[RunKind(run["kind"])]
        if step not in steps:
            raise StepOrderError(f"{step} is not a step of {run['kind']} runs")
        completed = {a["step"] for a in run["step_attempts"] if a["status"] == RunStatus.COMPLETED.value}
        if step.value in completed:
            return run["counts"].get(step.value, {})
        missing = [s for s in steps[: steps.index(step)] if s.value not in completed]
        if missing:
            raise StepOrderError(f"{step} requires completed steps: {', '.join(missing)}")
        if run["status"] == RunStatus.FAILED.value:
            self._runs.acquire(run_id)
            run = self._runs.get(run_id)

        attempt_number = 1 + sum(1 for a in run["step_attempts"] if a["step"] == step.value)
        self._runs.append_attempt(run_id, {
            "step": step.value,
            "attempt_number": attempt_number,
            "status": RunStatus.RUNNING.value,
            "started_at": self._clock(),
            "finished_at": None,
            "error": None,
            "counts": None,
        })
        context = {"run_id": run_id, "step": step.value, "attempt": attempt_number}
        logger.info("step attempt started", extra=context)
        try:
            counts = self._handlers[step](run)
        except Exception as error:
            cause = self._error_cause(error)
            now = self._clock()
            self._runs.finish_attempt(run_id, step, attempt_number, {
                "status": RunStatus.FAILED.value,
                "finished_at": now,
                "error": {"type": type(cause).__name__, "message": str(cause)[:_MAX_ERROR_CHARS]},
            })
            self._runs.release(run_id, RunStatus.FAILED.value, now)
            logger.error("step attempt failed", extra={**context, "error_type": type(cause).__name__}, exc_info=True)
            if cause is error:
                raise
            raise cause from error

        now = self._clock()
        self._runs.finish_attempt(run_id, step, attempt_number, {
            "status": RunStatus.COMPLETED.value,
            "finished_at": now,
            "counts": counts,
        })
        self._runs.update(run_id, {f"counts.{step.value}": counts, "updated_at": now})
        logger.info("step attempt completed", extra={**context, "counts": counts})
        if step == steps[-1]:
            self._runs.release(run_id, RunStatus.COMPLETED.value, now)
            logger.info("processing run completed", extra={"run_id": run_id})
        return counts

    def abort(self, run_id: str, error: BaseException) -> None:
        """Mark a still-running run as FAILED and release its lock (idempotent).

        Used when the process is interrupted outside a step attempt, e.g. right
        after `create_run`; failures inside a step are already recorded by `run_step`.

        Args:
            run_id: Run to abort.
            error: Cause recorded on any attempt still marked RUNNING.
        """

        run = self._runs.get(run_id)
        if run["status"] != RunStatus.RUNNING.value:
            return
        now = self._clock()
        failure = {"type": type(error).__name__, "message": str(error)[:_MAX_ERROR_CHARS]}
        for attempt in run["step_attempts"]:
            if attempt["status"] == RunStatus.RUNNING.value:
                self._runs.finish_attempt(run_id, Step(attempt["step"]), attempt["attempt_number"],
                                          {"status": RunStatus.FAILED.value, "finished_at": now, "error": failure})
        self._runs.release(run_id, RunStatus.FAILED.value, now)
        logger.warning("processing run aborted", extra={"run_id": run_id, "error_type": type(error).__name__})

    def execute(self, run_id: str) -> dict:
        """Run every remaining step of a run in order.

        Args:
            run_id: Run to execute or resume.

        Returns:
            Final run document.

        Raises:
            Exception: The first failing step's error, after it is recorded.
        """

        run = self._runs.get(run_id)
        for step in STEPS_BY_KIND[RunKind(run["kind"])]:
            self.run_step(run_id, step)
        return self._runs.get(run_id)
