"""Define private command schemas shared by scraper HTTP services."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel
from trend_contracts import HealthStatus, Source

from scraper_shared.api.commands import PollCommand


class PollState(StrEnum):
    """Describe the execution state of one accepted scraper command."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PollResultPayload(BaseModel):
    """Expose the final source health and bounded result counters."""

    health_status: HealthStatus
    targets_requested: int
    targets_failed: int
    items_published: int


class PollErrorPayload(BaseModel):
    """Expose a stable failure code without returning an internal traceback."""

    code: str
    message: str


class PollSnapshot(BaseModel):
    """Represent the authoritative in-memory status of one accepted poll."""

    poll_id: str
    command_id: str
    source: Source
    state: PollState
    accepted_at: str
    started_at: str | None
    finished_at: str | None
    result: PollResultPayload | None
    error: PollErrorPayload | None
