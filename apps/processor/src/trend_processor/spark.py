"""Create and share the Spark session used by Spark-backed steps."""

from __future__ import annotations

import ctypes
import gc
import logging
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from pyspark.sql import SparkSession

from trend_processor.config import Settings

logger = logging.getLogger("trend_processor.spark")


def create_spark(settings: Settings) -> SparkSession:
    """Build or reuse a Spark session for local or cluster execution.

    Args:
        settings: Processor settings (master URL, connector JARs, extra properties).

    Returns:
        Active Spark session.
    """

    builder = (
        SparkSession.builder.master(settings.spark_master)
        .appName("trend-processor")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.ui.showConsoleProgress", "false")
    )
    # Applied before the JVM starts, so driver memory and other launch-time properties take effect.
    for key, value in settings.spark_conf:
        builder = builder.config(key, value)
    if settings.spark_jars:
        # Shipped to executors automatically, so cluster workers need no separate JAR install.
        builder = builder.config("spark.jars", ",".join(settings.spark_jars))
    return builder.getOrCreate()


class SparkProvider:
    """Share one lazily created session across jobs and stop it after an idle period.

    Each job runs inside a Spark job group named after its job ID, so the
    Backend's cancel request can stop exactly that job's Spark work.
    """

    def __init__(
        self,
        settings: Settings,
        idle_seconds: float,
        factory: Callable[[Settings], SparkSession] = create_spark,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Configure the provider without starting Spark.

        Args:
            settings: Processor settings passed to the factory.
            idle_seconds: Stop the session after this long without a job.
            factory: Session factory (replaceable in tests).
            clock: Monotonic clock.
        """

        self._settings = settings
        self._idle_seconds = idle_seconds
        self._factory = factory
        self._clock = clock
        self._lock = threading.Lock()
        self._session: SparkSession | None = None
        self._busy = False
        self._last_used = clock()

    @contextmanager
    def job(self, job_id: str) -> Iterator[SparkSession]:
        """Yield the session with this thread's Spark job group set to `job_id`.

        Args:
            job_id: Job identity used as the cancellable job group.

        Returns:
            Context manager yielding the active session.
        """

        with self._lock:
            if self._session is None:
                logger.info("starting spark session", extra={"step": "SPARK"})
                self._session = self._factory(self._settings)
            self._busy = True
            session = self._session
        try:
            session.sparkContext.setJobGroup(job_id, f"processor job {job_id}", interruptOnCancel=True)
            yield session
        finally:
            with self._lock:
                self._busy = False
                self._last_used = self._clock()

    def cancel(self, job_id: str) -> None:
        """Cancel running Spark jobs of one job group; a no-op without a session.

        Args:
            job_id: Job group to cancel.
        """

        with self._lock:
            session = self._session
        if session is not None:
            session.sparkContext.cancelJobGroup(job_id)

    def stop_if_idle(self) -> bool:
        """Stop the session when no job used it for `idle_seconds`.

        Returns:
            True when a session was stopped.
        """

        with self._lock:
            if self._session is None or self._busy or self._clock() - self._last_used < self._idle_seconds:
                return False
            session, self._session = self._session, None
        logger.info("stopping idle spark session", extra={"step": "SPARK"})
        session.stop()
        _shutdown_gateway()
        release_process_memory()
        return True

    def stop(self) -> None:
        """Stop the session if one is running; the next job starts a new one.

        Called at process shutdown and by the last Spark step of a run, whose JVM would otherwise hold its memory
        through the clustering steps.
        """

        with self._lock:
            session, self._session = self._session, None
        if session is not None:
            session.stop()
            _shutdown_gateway()


def _shutdown_gateway() -> None:
    """Terminate the Py4J gateway and its SparkSubmit JVM subprocess so idle RAM is returned to the OS."""

    from pyspark import SparkContext

    gateway = getattr(SparkContext, "_gateway", None)
    if gateway is not None:
        try:
            gateway.shutdown()
        except Exception:
            logger.debug("py4j gateway shutdown raised", exc_info=True)
        proc = getattr(gateway, "proc", None)
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2)
                except Exception:
                    logger.debug("spark jvm kill raised", exc_info=True)
    SparkContext._gateway = None
    SparkContext._jvm = None


def release_process_memory() -> None:
    """Collect Python garbage and ask glibc to return freed heap arenas to the OS."""

    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except OSError:
        return
