"""Unit tests for SparkProvider idle shutdown and JVM gateway cleanup."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from trend_processor.spark import (
    SparkProvider,
    _shutdown_gateway,
    release_process_memory,
)


class SparkIdleCleanupTests(unittest.TestCase):
    """Verify idle Spark sessions stop both the SparkContext and the Py4J JVM gateway."""

    def test_shutdown_gateway_terminates_jvm_and_resets_context_globals(self) -> None:
        """Shut down the Py4J gateway, terminate its JVM process, and clear SparkContext globals."""

        proc = MagicMock()
        proc.poll.return_value = None
        gateway = MagicMock()
        gateway.proc = proc
        fake_sc = SimpleNamespace(_gateway=gateway, _jvm=object())

        with patch.dict("sys.modules", {"pyspark": SimpleNamespace(SparkContext=fake_sc)}):
            _shutdown_gateway()

        gateway.shutdown.assert_called_once()
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once_with(timeout=5)
        self.assertIsNone(fake_sc._gateway)
        self.assertIsNone(fake_sc._jvm)

    def test_stop_if_idle_calls_session_stop_and_gateway_shutdown(self) -> None:
        """Stop the session and tear down the gateway once idle_seconds have elapsed."""

        now = [100.0]
        session = MagicMock()
        provider = SparkProvider(
            settings=MagicMock(),
            idle_seconds=60.0,
            factory=lambda _s: session,
            clock=lambda: now[0],
        )
        with provider.job("job-1"):
            self.assertFalse(provider.stop_if_idle())
        now[0] = 120.0
        self.assertFalse(provider.stop_if_idle())
        now[0] = 161.0
        with patch("trend_processor.spark._shutdown_gateway") as shutdown_mock, \
                patch("trend_processor.spark.release_process_memory") as trim_mock:
            self.assertTrue(provider.stop_if_idle())
        session.stop.assert_called_once()
        shutdown_mock.assert_called_once()
        trim_mock.assert_called_once()

    def test_release_process_memory_runs_without_error(self) -> None:
        """Collect garbage and call malloc_trim safely on Linux."""

        release_process_memory()
