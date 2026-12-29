"""Wait for MongoDB to come back instead of failing a step on a short outage."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from pymongo.errors import ConnectionFailure, CursorNotFound

from trend_processor.steps.base import JobCancelled, StepError

logger = logging.getLogger("trend_processor.mongo_wait")

MONGO_UNAVAILABLE = "MONGO_UNAVAILABLE"
# Starts the message of that failure; it is all that survives when Spark wraps a task's exception.
OUTAGE_MESSAGE = "MongoDB was unreachable for"
_FIRST_PAUSE_SECONDS = 1.0
_LONGEST_PAUSE_SECONDS = 30.0
# Lost connections, elections and shutdowns are ConnectionFailure; a restarted server has also forgotten open cursors.
_OUTAGE = (ConnectionFailure, CursorNotFound)


@dataclass(frozen=True)
class MongoWait:
    """Repeat an operation while MongoDB is unreachable.

    Operations must be safe to repeat from their start. Without `is_cancelled` the object can be sent to Spark tasks,
    which Spark itself stops when the job is cancelled.

    Attributes:
        max_seconds: Longest outage to sit out per operation; 0 fails on the first lost connection.
        is_cancelled: Returns True once the job was cancelled.
        sleep: Pause function (replaceable in tests).
        clock: Monotonic clock (replaceable in tests).
    """

    max_seconds: float = 0
    is_cancelled: Callable[[], bool] | None = None
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic

    def __call__[T](self, operation: Callable[[], T]) -> T:
        """Run the operation, waiting longer after every lost connection.

        Args:
            operation: Reads or idempotent writes to run.

        Returns:
            The operation's result.

        Raises:
            JobCancelled: The job was cancelled during the wait.
            StepError: `MONGO_UNAVAILABLE` when the outage outlasted `max_seconds`.
        """

        since: float | None = None
        pause = _FIRST_PAUSE_SECONDS
        while True:
            started = self.clock()
            try:
                return operation()
            except _OUTAGE as error:
                since = started if since is None else since
                waited = self.clock() - since
                if waited >= self.max_seconds:
                    raise StepError(MONGO_UNAVAILABLE, f"{OUTAGE_MESSAGE} {waited:.0f} seconds: {type(error).__name__}") from error
                pause_now = min(pause, self.max_seconds - waited)
                logger.warning("mongodb unreachable for %.0f s, trying again in %.0f s", waited, pause_now,
                               extra={"step": "BUILD_DOCUMENTS", "error_type": type(error).__name__})
                self._pause(pause_now)
                pause = min(pause * 2, _LONGEST_PAUSE_SECONDS)

    def _pause(self, seconds: float) -> None:
        """Sleep in short stretches so a cancelled job stops within a second."""

        end = self.clock() + seconds
        while (left := end - self.clock()) > 0:
            if self.is_cancelled is not None and self.is_cancelled():
                raise JobCancelled()
            self.sleep(min(left, 1.0))
