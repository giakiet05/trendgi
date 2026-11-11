"""Expose private poll commands, status snapshots, and process probes."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from scraper_shared.api.schemas import PollCommand, PollSnapshot, ControlCommand
from scraper_shared.control import ControlConflict
from scraper_shared.api.worker import (
    CommandConflictError,
    InvalidTargetError,
    PollManager,
    PollManagerNotReadyError,
    PollQueueFullError,
)
from scraper_shared.kafka import KafkaPublisher
from trend_contracts import Source


router = APIRouter()


@dataclass(frozen=True, slots=True)
class ApiRuntime:
    """Hold the process-owned poll manager and Kafka adapter."""

    manager: PollManager
    publisher: KafkaPublisher
    source: Source
    setup_problem: str | None = None
    runtime_defaults: dict[str, int | float | bool] | None = None


def _runtime(request: Request) -> ApiRuntime:
    """Return initialized application state or reject requests during startup."""

    runtime = getattr(request.app.state, "runtime", None)
    if not isinstance(runtime, ApiRuntime):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "SCRAPER_NOT_READY", "message": "Scraper is not initialized"},
        )
    return runtime


@router.post("/internal/polls", response_model=PollSnapshot, status_code=status.HTTP_202_ACCEPTED)
async def create_poll(command: PollCommand, request: Request, response: Response) -> PollSnapshot:
    """Accept one asynchronous poll command and return its current snapshot."""

    runtime = _runtime(request)
    if runtime.setup_problem is not None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "SCRAPER_NOT_READY", "message": "Scraper configuration requires attention"},
        )
    manager = runtime.manager
    try:
        record, created = manager.submit(command)
    except CommandConflictError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "COMMAND_ID_REUSED", "message": str(error)},
        ) from error
    except InvalidTargetError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "INVALID_TARGET", "message": str(error)},
        ) from error
    except PollQueueFullError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "SCRAPER_BUSY", "message": str(error)},
        ) from error
    except PollManagerNotReadyError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "SCRAPER_NOT_READY", "message": str(error)},
        ) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return record.snapshot()


@router.get("/internal/polls/{poll_id}", response_model=PollSnapshot)
async def get_poll(poll_id: str, request: Request) -> PollSnapshot:
    """Return the latest snapshot for one retained poll identity."""

    record = _runtime(request).manager.get(poll_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "POLL_NOT_FOUND", "message": "Poll is unknown or no longer retained"},
        )
    return record.snapshot()


@router.put("/internal/polls/{poll_id}/control", response_model=PollSnapshot)
async def control_poll(poll_id: str, command: ControlCommand, request: Request) -> PollSnapshot:
    """Accept an ordered control request; only the collector can acknowledge pause/cancel."""
    record = _runtime(request).manager.get(poll_id)
    if record is None:
        raise HTTPException(404, detail={"code": "POLL_NOT_FOUND", "message": "Poll is unknown or no longer retained"})
    try:
        record.control.request(command.action, command.control_revision)
    except ControlConflict as error:
        raise HTTPException(409, detail={"code": "CONTROL_CONFLICT", "message": str(error)}) from error
    return record.snapshot()


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, str]:
    """Report that the HTTP process and event loop are alive."""

    return {"status": "alive", "service": f"{_runtime(request).source}-scraper"}


@router.get("/readyz", response_model=None)
async def readyz(request: Request) -> Response:
    """Check the poll worker and Kafka metadata before accepting work."""

    runtime = _runtime(request)
    service_name = f"{runtime.source}-scraper"
    if runtime.setup_problem is not None:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "service": service_name, "reason": runtime.setup_problem},
        )
    if not runtime.manager.is_running:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "service": service_name, "reason": "worker_unavailable"},
        )
    kafka_ready = await asyncio.to_thread(runtime.publisher.is_ready, 1.0)
    if not kafka_ready:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "service": service_name, "reason": "kafka_unavailable"},
        )
    return JSONResponse(status_code=status.HTTP_200_OK, content={"status": "ready", "service": service_name})


@router.get("/internal/runtime-config")
async def get_runtime_config(request: Request) -> dict[str, object]:
    """Expose startup runtime defaults without requiring Kafka/browser readiness.

    Only the allowlisted numeric projection is returned; unavailable startup
    settings produce HTTP 503 and no credentials or process configuration.
    """

    runtime = _runtime(request)
    if runtime.runtime_defaults is None:
        raise HTTPException(status_code=503, detail={"code": "SCRAPER_NOT_READY", "message": "Runtime defaults are unavailable"})
    return {"source": runtime.source, "defaults": runtime.runtime_defaults}
