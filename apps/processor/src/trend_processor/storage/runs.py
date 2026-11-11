"""MongoDB implementation of the processing-run repository."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from pymongo import DESCENDING
from pymongo.database import Database
from pymongo.errors import DuplicateKeyError

from trend_processor.execution.models import (
    OffsetRange,
    RunInProgressError,
    RunKind,
    RunNotFoundError,
    RunStatus,
    Step,
)
from trend_processor.storage.mongo import RUNS


class MongoRunRepository:
    """Store `processing_runs`; the partial unique `active` index enforces one running run."""

    def __init__(self, db: Database) -> None:
        """Bind the repository to a database.

        Args:
            db: Processor database.
        """

        self._runs = db[RUNS]

    def create(self, run: dict) -> None:
        """Insert a run that holds the lock.

        Args:
            run: Complete run document with `active: True`.

        Raises:
            RunInProgressError: Another run holds the lock.
        """

        try:
            self._runs.insert_one(run)
        except DuplicateKeyError as error:
            raise RunInProgressError("another processing run is active") from error

    def get(self, run_id: str) -> dict:
        """Return a run document.

        Args:
            run_id: Run ID.

        Returns:
            Run document.

        Raises:
            RunNotFoundError: Unknown run.
        """

        run = self._runs.find_one({"_id": run_id})
        if run is None:
            raise RunNotFoundError(run_id)
        return run

    def acquire(self, run_id: str) -> None:
        """Mark a failed run as running again and take the lock.

        Args:
            run_id: Failed run being retried.

        Raises:
            RunInProgressError: Another run holds the lock.
        """

        try:
            self._runs.update_one(
                {"_id": run_id, "status": RunStatus.FAILED.value},
                {"$set": {"active": True, "status": RunStatus.RUNNING.value, "finished_at": None,
                          "updated_at": datetime.now(timezone.utc)}},
            )
        except DuplicateKeyError as error:
            raise RunInProgressError("another processing run is active") from error

    def update(self, run_id: str, fields: Mapping[str, object]) -> None:
        """Set fields (dotted paths allowed) on a run.

        Args:
            run_id: Run ID.
            fields: Values to set.
        """

        self._runs.update_one({"_id": run_id}, {"$set": dict(fields)})

    def append_attempt(self, run_id: str, attempt: dict) -> None:
        """Append a step attempt.

        Args:
            run_id: Run ID.
            attempt: Attempt record.
        """

        self._runs.update_one({"_id": run_id}, {"$push": {"step_attempts": attempt}})

    def finish_attempt(self, run_id: str, step: Step, attempt_number: int, fields: Mapping[str, object]) -> None:
        """Record the outcome of one attempt.

        Args:
            run_id: Run ID.
            step: Attempted step.
            attempt_number: Attempt number within the step.
            fields: Attempt fields to set (status, finished_at, error, counts).
        """

        self._runs.update_one(
            {"_id": run_id},
            {"$set": {f"step_attempts.$[attempt].{key}": value for key, value in fields.items()}},
            array_filters=[{"attempt.step": step.value, "attempt.attempt_number": attempt_number}],
        )

    def release(self, run_id: str, status: str, finished_at: datetime) -> None:
        """Set the run outcome and release the lock.

        Args:
            run_id: Run ID.
            status: COMPLETED or FAILED.
            finished_at: Outcome time.
        """

        self._runs.update_one(
            {"_id": run_id},
            {"$set": {"status": status, "finished_at": finished_at, "updated_at": finished_at}, "$unset": {"active": ""}},
        )

    def last_completed_ranges(self, kind: RunKind) -> list[OffsetRange]:
        """Return the sealed offsets of the latest completed run of a kind.

        Args:
            kind: Run kind (INGEST for offset planning).

        Returns:
            Offset ranges; empty when no run completed yet.
        """

        run = self._runs.find_one(
            {"kind": kind.value, "status": RunStatus.COMPLETED.value},
            sort=[("finished_at", DESCENDING)],
            projection={"input.offsets": 1},
        )
        if run is None:
            return []
        return [OffsetRange.from_dict(value) for value in run["input"]["offsets"]]
