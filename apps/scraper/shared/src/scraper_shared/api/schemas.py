"""Define private command schemas shared by scraper HTTP services."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from trend_contracts import HealthStatus, Source

# Re-exported for routes and scrapers that import every API schema from this module.
from scraper_shared.api.commands import PollCommand as PollCommand


class PollState(StrEnum):
    """Describe the execution state of one accepted scraper command."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    PAUSE_REQUESTED = "PAUSE_REQUESTED"
    PAUSED = "PAUSED"
    RESUME_REQUESTED = "RESUME_REQUESTED"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class MediaCountersPayload(BaseModel):
    """Expose nullable archive counters so legacy or unsupported sources stay unknown."""

    media_discovered: int | None = None
    media_stored: int | None = None
    media_failed: int | None = None
    media_bytes_stored: int | None = None
    items_media_incomplete: int | None = None


class PollProgressPayload(MediaCountersPayload):
    """Describe live confirmed progress without inventing a terminal health outcome."""

    items_published: int = 0


class PollResultPayload(MediaCountersPayload):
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
    progress: PollProgressPayload | None = None
    snapshot_revision: int = 0
    control_revision: int = 0


class ControlCommand(BaseModel):
    """Require one ordered, closed control request from the backend."""

    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "cancel"]
    control_revision: int = Field(gt=0, strict=True)
