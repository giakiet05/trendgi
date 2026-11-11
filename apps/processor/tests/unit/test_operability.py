"""Unit tests for twelve-factor configuration and signal-driven shutdown."""

from __future__ import annotations

import io
import logging
import os
import signal
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from unittest.mock import patch

from test_execution import Clock, FakeRuns
from trend_processor.__main__ import main
from trend_processor.config import Settings, parse_spark_conf
from trend_processor.execution.models import RunKind, Step
from trend_processor.execution.service import ExecutionService
from trend_processor.logs import log_level_from_env
from trend_processor.signals import ProcessInterrupted, effective_error, interruptible, signals_deferred

BASE_ENV = {"PROCESSOR_MONGODB_URI": "mongodb://m", "KAFKA_BOOTSTRAP_SERVERS": "kafka:9092"}


class ConfigTests(unittest.TestCase):
    """Operational knobs come from the environment and are validated."""

    def test_spark_conf_pairs(self) -> None:
        """Semicolon-separated spark.* pairs keep order and tolerate whitespace."""

        self.assertEqual(parse_spark_conf(" spark.driver.memory=4g ; spark.executor.cores=2;"),
                         (("spark.driver.memory", "4g"), ("spark.executor.cores", "2")))
        self.assertEqual(parse_spark_conf(""), ())
        self.assertEqual(parse_spark_conf("spark.executor.extraJavaOptions=-Da=b -Dc=d"),
                         (("spark.executor.extraJavaOptions", "-Da=b -Dc=d"),))

    def test_spark_conf_rejects_bad_entries(self) -> None:
        """Malformed, non-spark and repeated keys are rejected."""

        for value in ("spark.driver.memory", "driver.memory=4g", "spark.a=1;spark.a=2", "spark.a="):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_spark_conf(value)

    def test_timeouts_and_spark_conf_from_env(self) -> None:
        """Timeouts default sensibly and are overridable; Spark conf flows into settings."""

        defaults = Settings.from_env(BASE_ENV)
        self.assertEqual((defaults.mongo.timeout_ms, defaults.kafka_timeout_seconds, defaults.spark_conf), (10000, 10, ()))
        custom = Settings.from_env({**BASE_ENV, "PROCESSOR_MONGODB_TIMEOUT_MS": "2500", "PROCESSOR_KAFKA_TIMEOUT_SECONDS": "3",
                                    "PROCESSOR_SPARK_CONF": "spark.executor.memory=2g"})
        self.assertEqual((custom.mongo.timeout_ms, custom.kafka_timeout_seconds), (2500, 3))
        self.assertEqual(custom.spark_conf, (("spark.executor.memory", "2g"),))
        with self.assertRaisesRegex(ValueError, "PROCESSOR_MONGODB_TIMEOUT_MS"):
            Settings.from_env({**BASE_ENV, "PROCESSOR_MONGODB_TIMEOUT_MS": "-1"})

    def test_log_level(self) -> None:
        """Level names are case-insensitive; unknown names are rejected and the CLI exits 2."""

        self.assertEqual(log_level_from_env({}), logging.INFO)
        self.assertEqual(log_level_from_env({"PROCESSOR_LOG_LEVEL": "debug"}), logging.DEBUG)
        with self.assertRaises(ValueError):
            log_level_from_env({"PROCESSOR_LOG_LEVEL": "LOUD"})
        with patch.dict(os.environ, {"PROCESSOR_LOG_LEVEL": "LOUD"}), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["ingest"]), 2)


class SignalTests(unittest.TestCase):
    """Termination signals become a recordable exception."""

    def test_sigterm_raises_and_handlers_are_restored(self) -> None:
        """SIGTERM inside the context raises ProcessInterrupted; the old handler returns afterwards."""

        previous = signal.getsignal(signal.SIGTERM)
        with self.assertRaises(ProcessInterrupted) as caught:
            with interruptible():
                os.kill(os.getpid(), signal.SIGTERM)
                signal.pause()
        self.assertEqual(caught.exception.signal_number, signal.SIGTERM)
        self.assertEqual(str(caught.exception), "interrupted by SIGTERM")
        self.assertIs(signal.getsignal(signal.SIGTERM), previous)

    def test_deferred_section_postpones_signal_until_it_ends(self) -> None:
        """A signal inside signals_deferred is raised only after the section completes."""

        progress = []
        with self.assertRaises(ProcessInterrupted):
            with interruptible():
                with signals_deferred():
                    os.kill(os.getpid(), signal.SIGTERM)
                    progress.append("startup finished")
                progress.append("unreachable")
        self.assertEqual(progress, ["startup finished"])

    def test_wrapped_signal_errors_are_recorded_as_interruptions(self) -> None:
        """A library error caused by the handler is recorded and raised as ProcessInterrupted."""

        class WrappedError(Exception):
            """Stand-in for py4j's Py4JNetworkError."""

        def handler(_run: dict) -> dict:
            """Simulate py4j catching the handler's exception and raising its own."""

            try:
                os.kill(os.getpid(), signal.SIGTERM)
                signal.pause()
            except ProcessInterrupted as error:
                raise WrappedError("Error while sending or receiving") from error
            return {}

        runs = FakeRuns()
        service = ExecutionService(runs, {Step.SEAL_INPUT: handler}, clock=Clock(), id_factory=lambda: "r2",
                                   error_cause=effective_error)
        run_id = service.create_run(RunKind.INGEST, version="v1")
        with self.assertRaises(ProcessInterrupted), interruptible():
            service.run_step(run_id, Step.SEAL_INPUT)
        error = runs.get(run_id)["step_attempts"][0]["error"]
        self.assertEqual(error["type"], "ProcessInterrupted")
        self.assertIsInstance(effective_error(ValueError("x")), ProcessInterrupted)  # kept for the caller to classify
        with interruptible():
            self.assertIsInstance(effective_error(ValueError("x")), ValueError)  # a new block starts clean

    def test_abort_releases_lock_and_fails_running_attempt(self) -> None:
        """abort() closes a dangling attempt, fails the run and is a no-op afterwards."""

        runs = FakeRuns()
        service = ExecutionService(runs, {}, clock=Clock(), id_factory=lambda: "r1")
        run_id = service.create_run(RunKind.INGEST, version="v1")
        runs.append_attempt(run_id, {"step": Step.SEAL_INPUT.value, "attempt_number": 1, "status": "RUNNING",
                                     "started_at": datetime.now(timezone.utc), "finished_at": None, "error": None})
        service.abort(run_id, ProcessInterrupted(signal.SIGTERM))
        run = runs.get(run_id)
        self.assertEqual(run["status"], "FAILED")
        self.assertNotIn("active", run)
        self.assertEqual(run["step_attempts"][0]["error"], {"type": "ProcessInterrupted", "message": "interrupted by SIGTERM"})
        finished_at = run["finished_at"]
        service.abort(run_id, ProcessInterrupted(signal.SIGTERM))
        self.assertEqual(runs.get(run_id)["finished_at"], finished_at)


if __name__ == "__main__":
    unittest.main()
