"""Define private command schemas shared by scraper HTTP services."""

from __future__ import annotations

from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator
from trend_contracts import HealthStatus, Source


class PollState(StrEnum):
    """Describe the execution state of one accepted scraper command."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class PollCommand(BaseModel):
    """Validate one idempotent command submitted by the Go backend."""

    model_config = ConfigDict(extra="forbid")

    command_id: str
    targets: list[str] | None = None

    @field_validator("command_id")
    @classmethod
    def validate_command_id(cls, value: str) -> str:
        """Require a canonical UUIDv7 command identity and return its string form."""

        try:
            parsed = UUID(value)
        except (ValueError, AttributeError) as error:
            raise ValueError("command_id must be a UUIDv7") from error
        if parsed.version != 7:
            raise ValueError("command_id must be a UUIDv7")
        return str(parsed)

    @field_validator("targets")
    @classmethod
    def validate_targets(cls, value: list[str] | None) -> list[str] | None:
        """Normalize target names and reject empty or duplicate selections."""

        if value is None:
            return None
        normalized = [target.strip() for target in value]
        if not normalized or any(not target for target in normalized):
            raise ValueError("targets must contain at least one nonempty name")
        if len(set(normalized)) != len(normalized):
            raise ValueError("targets must not contain duplicates")
        return normalized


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
