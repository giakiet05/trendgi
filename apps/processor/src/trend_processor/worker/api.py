"""Private HTTP API of the job worker; reachable only from the Backend network."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from trend_processor.worker.jobs import (
    CommandConflictError,
    ControlConflictError,
    JobManager,
    WorkerBusyError,
    WorkerNotReadyError,
)
from trend_processor.worker.schemas import ControlCommand, JobCommand

logger = logging.getLogger("trend_processor.worker.api")


@dataclass
class WorkerRuntime:
    """Objects the API needs; the composition root builds them.

    Attributes:
        manager: Job manager.
        version: Preprocessing version this worker builds.
        check_dependencies: Returns names of unavailable dependencies (empty when ready).
        close: Releases Spark and database resources after the manager stops.
        watermarks: Returns `(low, high)` per `(topic, partition)` of the raw topics.
        offsets_at: Returns the offset per `(topic, partition)` of the raw topics for "earliest", "latest" or a time.
        llm: Language models the worker calls, or None without one; the Backend pins them per backtest series.
    """

    manager: JobManager
    version: str
    check_dependencies: Callable[[], list[str]]
    close: Callable[[], None]
    watermarks: Callable[[], dict[tuple[str, int], tuple[int, int]]] = lambda: {}
    offsets_at: Callable[[datetime | str], dict[tuple[str, int], int]] = lambda target: {}
    llm: dict[str, str] | None = None


def _error(status: int, code: str, message: str) -> JSONResponse:
    """Build the stable private error body."""

    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def submit_job(runtime: WorkerRuntime, command: JobCommand) -> JSONResponse:
    """Accept or replay a job.

    Args:
        runtime: Worker runtime.
        command: Validated job command.

    Returns:
        202 for a new job, 200 for an identical replay, 409 on conflict or busy, 503 when not ready.
    """

    try:
        snapshot, created = runtime.manager.submit(command)
    except WorkerNotReadyError as error:
        return _error(503, "WORKER_NOT_READY", str(error))
    except CommandConflictError as error:
        return _error(409, "COMMAND_CONFLICT", str(error))
    except WorkerBusyError as error:
        return _error(409, "WORKER_BUSY", str(error))
    return JSONResponse(snapshot.model_dump(mode="json"), status_code=202 if created else 200)


def get_job(runtime: WorkerRuntime, job_id: str) -> JSONResponse:
    """Return one job snapshot or 404 when unknown."""

    snapshot = runtime.manager.get(job_id)
    if snapshot is None:
        return _error(404, "JOB_NOT_FOUND", "The job is unknown to this worker.")
    return JSONResponse(snapshot.model_dump(mode="json"))


def control_job(runtime: WorkerRuntime, job_id: str, command: ControlCommand) -> JSONResponse:
    """Apply a cancel request; 404 for unknown jobs, 409 for stale or finished ones."""

    try:
        snapshot = runtime.manager.control(job_id, command)
    except KeyError:
        return _error(404, "JOB_NOT_FOUND", "The job is unknown to this worker.")
    except ControlConflictError as error:
        return _error(409, "CONTROL_CONFLICT", str(error))
    return JSONResponse(snapshot.model_dump(mode="json"))


def get_watermarks(runtime: WorkerRuntime) -> JSONResponse:
    """Return Kafka watermarks of the raw topics so the Backend can compute ingest backlog.

    Returns:
        200 with `{partitions: [{topic, partition, low, high}]}`, or 503 when Kafka cannot be read.
    """

    try:
        marks = runtime.watermarks()
    except Exception as error:
        logger.warning("watermarks unavailable", exc_info=True)
        return _error(503, "KAFKA_UNAVAILABLE", type(error).__name__)
    partitions = [{"topic": topic, "partition": partition, "low": low, "high": high} for (topic, partition), (low, high) in sorted(marks.items())]
    return JSONResponse({"partitions": partitions})


def get_offsets(runtime: WorkerRuntime, at: str) -> JSONResponse:
    """Return the offset per partition a Kafka read point set to `at` would start from.

    Args:
        runtime: Worker runtime.
        at: "earliest", "latest" or an ISO time with zone (Kafka timestamps are when events entered Kafka).

    Returns:
        200 with `{partitions: [{topic, partition, offset}]}`, 422 for an invalid `at`, or 503 when Kafka cannot be read.
    """

    target: datetime | str = at
    if at not in ("earliest", "latest"):
        try:
            target = datetime.fromisoformat(at)
        except ValueError:
            return _error(422, "INVALID_READ_POINT", "at must be earliest, latest or an ISO time with zone.")
        if target.tzinfo is None:
            return _error(422, "INVALID_READ_POINT", "at must carry a time zone.")
    try:
        offsets = runtime.offsets_at(target)
    except Exception as error:
        logger.warning("offsets unavailable", exc_info=True)
        return _error(503, "KAFKA_UNAVAILABLE", type(error).__name__)
    partitions = [{"topic": topic, "partition": partition, "offset": offset} for (topic, partition), offset in sorted(offsets.items())]
    return JSONResponse({"partitions": partitions})


def readiness(runtime: WorkerRuntime) -> JSONResponse:
    """Report readiness of the worker thread and its dependencies."""

    unavailable = [] if runtime.manager.is_running else ["job_worker"]
    unavailable += runtime.check_dependencies()
    body = {"status": "ready" if not unavailable else "not_ready", "preprocessing_version": runtime.version, "unavailable": unavailable}
    return JSONResponse(body, status_code=200 if not unavailable else 503)


def create_app(build_runtime: Callable[[], WorkerRuntime]) -> FastAPI:
    """Create the FastAPI app; the runtime is built at startup and closed at shutdown.

    Args:
        build_runtime: Composition-root factory.

    Returns:
        Configured application.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Start the job manager and stop it (interrupting a running job) on shutdown."""

        runtime = build_runtime()
        app.state.runtime = runtime
        runtime.manager.start()
        try:
            yield
        finally:
            runtime.manager.stop()
            runtime.close()

    app = FastAPI(title="trend-processor worker", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    def runtime_of(request: Request) -> WorkerRuntime:
        """Return the runtime created by the lifespan."""

        return request.app.state.runtime

    @app.post("/internal/jobs")
    def post_job(command: JobCommand, request: Request) -> JSONResponse:
        """Accept one step attempt."""

        return submit_job(runtime_of(request), command)

    @app.get("/internal/jobs/{job_id}")
    def read_job(job_id: str, request: Request) -> JSONResponse:
        """Return one job snapshot."""

        return get_job(runtime_of(request), job_id)

    @app.put("/internal/jobs/{job_id}/control")
    def put_control(job_id: str, command: ControlCommand, request: Request) -> JSONResponse:
        """Cancel a job."""

        return control_job(runtime_of(request), job_id, command)

    @app.get("/internal/watermarks")
    def read_watermarks(request: Request) -> JSONResponse:
        """Kafka watermarks of the raw topics."""

        return get_watermarks(runtime_of(request))

    @app.get("/internal/offsets")
    def read_offsets(at: str, request: Request) -> JSONResponse:
        """Kafka offsets of the raw topics for a read point."""

        return get_offsets(runtime_of(request), at)

    @app.get("/internal/models")
    def read_models(request: Request) -> dict[str, dict[str, str] | None]:
        """Language models this worker calls; null when none is configured."""

        return {"llm": runtime_of(request).llm}

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        """Liveness only."""

        return {"status": "ok"}

    @app.get("/readyz")
    def readyz(request: Request) -> JSONResponse:
        """Readiness of the worker and its dependencies."""

        return readiness(runtime_of(request))

    return app
