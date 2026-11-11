"""Protocols the execution service and steps depend on, so tests can use fakes."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Protocol

from trend_processor.execution.models import OffsetRange, RunKind, Step


class RunRepository(Protocol):
    """Persistence of `processing_runs` documents."""

    def create(self, run: dict) -> None:
        """Insert a new run holding the lock; raise RunInProgressError when another run holds it."""

    def get(self, run_id: str) -> dict:
        """Return one run; raise RunNotFoundError when absent."""

    def acquire(self, run_id: str) -> None:
        """Re-take the lock for a failed run being retried; raise RunInProgressError if held elsewhere."""

    def update(self, run_id: str, fields: Mapping[str, object]) -> None:
        """Set top-level fields of a run."""

    def append_attempt(self, run_id: str, attempt: dict) -> None:
        """Append one step attempt record."""

    def finish_attempt(self, run_id: str, step: Step, attempt_number: int, fields: Mapping[str, object]) -> None:
        """Update the matching step attempt with its outcome."""

    def release(self, run_id: str, status: str, finished_at: datetime) -> None:
        """Set the final status of the current execution and release the lock."""

    def last_completed_ranges(self, kind: RunKind) -> list[OffsetRange]:
        """Return sealed offsets of the most recent COMPLETED run of the given kind."""


class OffsetSource(Protocol):
    """Read Kafka partition watermarks."""

    def watermarks(self, topics: tuple[str, ...]) -> dict[tuple[str, int], tuple[int, int]]:
        """Return `(low, high)` watermarks keyed by `(topic, partition)`."""


# A step handler receives the current run document and returns counters to record.
StepHandler = Callable[[dict], dict]
