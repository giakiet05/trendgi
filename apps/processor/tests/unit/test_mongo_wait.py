"""Waiting out a MongoDB outage: what is retried, for how long, and how a wait ends."""

from __future__ import annotations

import pickle
import unittest

from pymongo.errors import (
    CursorNotFound,
    NotPrimaryError,
    OperationFailure,
    ServerSelectionTimeoutError,
)
from trend_processor.steps.base import JobCancelled, StepError
from trend_processor.steps.mongo_wait import MONGO_UNAVAILABLE, MongoWait


class Clock:
    """Clock that only moves while the code under test sleeps."""

    def __init__(self) -> None:
        """Start at zero."""

        self.now = 0.0

    def __call__(self) -> float:
        """Return the current time."""

        return self.now

    def sleep(self, seconds: float) -> None:
        """Move time forward."""

        self.now += seconds


class Flaky:
    """Operation that raises the given errors before it succeeds."""

    def __init__(self, *errors: Exception) -> None:
        """Queue the errors."""

        self.errors, self.calls = list(errors), 0

    def __call__(self) -> str:
        """Raise the next error or return `done`."""

        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "done"


class MongoWaitTests(unittest.TestCase):
    """Behaviour of `MongoWait` against a fake clock."""

    def setUp(self) -> None:
        """Create a clock per test."""

        self.clock = Clock()

    def wait(self, seconds: float, **options: object) -> MongoWait:
        """Build a wait bound to the fake clock."""

        return MongoWait(seconds, sleep=self.clock.sleep, clock=self.clock, **options)

    def test_outages_are_waited_out_with_growing_pauses(self) -> None:
        """Every kind of lost connection is retried after 1, 2, then 4 seconds."""

        operation = Flaky(NotPrimaryError("shutting down"), ServerSelectionTimeoutError("no server"), CursorNotFound("gone"))
        self.assertEqual(self.wait(600)(operation), "done")
        self.assertEqual((operation.calls, self.clock.now), (4, 7))

    def test_a_long_outage_fails_with_its_own_code(self) -> None:
        """The step ends when the outage outlasts the limit, never later."""

        with self.assertRaises(StepError) as raised:
            self.wait(60)(Flaky(*[ServerSelectionTimeoutError("no server")] * 50))
        self.assertEqual((raised.exception.code, self.clock.now), (MONGO_UNAVAILABLE, 60))

    def test_zero_fails_on_the_first_lost_connection(self) -> None:
        """A limit of 0 turns waiting off."""

        operation = Flaky(NotPrimaryError("shutting down"))
        self.assertRaises(StepError, self.wait(0), operation)
        self.assertEqual((operation.calls, self.clock.now), (1, 0))

    def test_other_errors_are_not_retried(self) -> None:
        """A bad query or a bug fails at once with its own error."""

        for error in (OperationFailure("bad query"), KeyError("x")):
            operation = Flaky(error)
            self.assertRaises(type(error), self.wait(600), operation)
            self.assertEqual(operation.calls, 1)

    def test_cancelling_ends_the_wait_within_a_second(self) -> None:
        """A cancelled job does not sit out the pause."""

        wait = self.wait(600, is_cancelled=lambda: self.clock.now >= 5)
        self.assertRaises(JobCancelled, wait, Flaky(*[ServerSelectionTimeoutError("no server")] * 50))
        self.assertLessEqual(self.clock.now, 6)

    def test_a_wait_without_cancellation_reaches_spark_tasks(self) -> None:
        """Spark pickles it into every task."""

        self.assertIn(b"MongoWait", pickle.dumps(MongoWait(600)))


if __name__ == "__main__":
    unittest.main()
