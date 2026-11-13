"""Shared contract between the job runner and step handlers."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from trend_processor.worker.schemas import JobInput


class JobCancelled(Exception):
    """Raised at a safe point when the Backend cancelled the running job."""


class StepError(Exception):
    """Expected step failure carrying a stable code the Backend can show.

    Attributes:
        code: Stable machine-readable failure code.
    """

    def __init__(self, code: str, message: str) -> None:
        """Store the code and message.

        Args:
            code: Stable failure code, e.g. `EMBEDDINGS_MISSING`.
            message: Human-readable explanation without secrets.
        """

        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class StepContext:
    """Per-job facilities a handler may use.

    Attributes:
        job_id: Job identity; also the Spark job group so cancellation can target it.
        run_id: Backend pipeline run identity, stored on written records for traceability.
        is_cancelled: Returns True once cancellation was requested.
        report_progress: Publishes intermediate counters to the job snapshot.
    """

    job_id: str
    run_id: str
    is_cancelled: Callable[[], bool] = lambda: False
    report_progress: Callable[[dict[str, int]], None] = lambda _counts: None

    def checkpoint(self) -> None:
        """Raise JobCancelled when cancellation was requested.

        Raises:
            JobCancelled: The job should stop at this safe point.
        """

        if self.is_cancelled():
            raise JobCancelled()


@dataclass(frozen=True)
class StepResult:
    """Outcome of one step.

    Attributes:
        counts: Counters reported to the Backend.
        output: Data later steps need (e.g. sealed offsets); JSON-serializable.
    """

    counts: dict[str, int]
    output: dict = field(default_factory=dict)


class StepHandler(Protocol):
    """Callable executing one step for one job."""

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Run the step; raise JobCancelled at safe points after cancellation."""
