"""Store processor run log lines in MongoDB `run_logs` for the dashboard (ADR-0021)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from pymongo import ASCENDING, IndexModel
from pymongo.collection import Collection
from pymongo.database import Database
from trend_contracts.run_logs import RUN_LOG_RETENTION_DAYS, RunLogHandler

from trend_processor.worker.schemas import JobCommand

RUN_LOGS = "run_logs"
PIPELINE = "PIPELINE"


def ensure_run_log_indexes(db: Database) -> None:
    """Create the read-order and TTL indexes; the server bootstrap declares the same ones.

    Args:
        db: Processor database.

    Raises:
        pymongo.errors.PyMongoError: Index creation failed.
    """

    db[RUN_LOGS].create_indexes([
        IndexModel([("run_id", ASCENDING), ("_id", ASCENDING)], name="run_order"),
        IndexModel([("at", ASCENDING)], name="ttl_at", expireAfterSeconds=RUN_LOG_RETENTION_DAYS * 86400),
    ])


class MongoRunLogSink:
    """Insert run log batches into `run_logs`."""

    def __init__(self, collection: Collection) -> None:
        """Bind the sink to a collection.

        Args:
            collection: The `run_logs` collection.
        """

        self._collection = collection

    def write(self, entries: list[dict[str, Any]]) -> None:
        """Insert entries in order; ObjectIds give the read order.

        Args:
            entries: Entries built by `RunLogHandler`.

        Raises:
            pymongo.errors.PyMongoError: The insert failed.
        """

        self._collection.insert_many([dict(entry) for entry in entries], ordered=True)

    def count(self, run_id: str) -> int:
        """Return how many lines a run already stored.

        Args:
            run_id: Pipeline run identifier.

        Returns:
            Stored line count.
        """

        return self._collection.count_documents({"run_id": run_id})


def pipeline_run_log(db: Database) -> Callable[[JobCommand], logging.Handler]:
    """Build the JobManager hook that stores each job's log lines.

    Args:
        db: Processor database.

    Returns:
        Function creating a handler tagged with the job's run, step and attempt; the
        run's existing line count is read so the line limit applies per run.
    """

    sink = MongoRunLogSink(db[RUN_LOGS])

    def build(command: JobCommand) -> logging.Handler:
        """Create the handler for one job."""

        context = {"kind": PIPELINE, "run_id": command.run_id, "step": command.step.value,
                   "attempt": command.attempt_number, "job_id": command.job_id}
        return RunLogHandler(sink, context, used=sink.count(command.run_id))

    return build
