"""Closed request and response schemas of the private job API."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from trend_contracts import Source


class JobStep(StrEnum):
    """Pipeline steps this worker can execute."""

    SEAL_INPUT = "SEAL_INPUT"
    INGEST = "INGEST"
    BUILD_DOCUMENTS = "BUILD_DOCUMENTS"


class JobKind(StrEnum):
    """Kind of pipeline run the job belongs to."""

    INGEST = "INGEST"
    REPROCESS = "REPROCESS"


class JobState(StrEnum):
    """Execution state of one accepted job."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


ACTIVE_STATES = frozenset({JobState.QUEUED, JobState.RUNNING, JobState.CANCEL_REQUESTED})


class Closed(BaseModel):
    """Reject unknown fields so contract drift fails loudly."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class OffsetRangeModel(Closed):
    """Half-open Kafka range `[start_offset, end_offset)`."""

    topic: str = Field(min_length=1)
    partition: int = Field(ge=0, strict=True)
    start_offset: int = Field(ge=0, strict=True)
    end_offset: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def _ordered(self) -> OffsetRangeModel:
        """Require end_offset >= start_offset."""

        if self.end_offset < self.start_offset:
            raise ValueError("end_offset must not be smaller than start_offset")
        return self


class CriteriaModel(Closed):
    """Reprocess selection: items last seen in `[last_seen_from, last_seen_until)`."""

    sources: list[Source] | None = None
    last_seen_from: datetime
    last_seen_until: datetime

    @model_validator(mode="after")
    def _window(self) -> CriteriaModel:
        """Require timezone-aware, non-empty windows."""

        if self.last_seen_from.tzinfo is None or self.last_seen_until.tzinfo is None:
            raise ValueError("criteria timestamps must include a timezone")
        if self.last_seen_from >= self.last_seen_until:
            raise ValueError("last_seen_from must be earlier than last_seen_until")
        return self


class JobInput(Closed):
    """Everything a step needs; the Backend supplies it so the worker keeps no run history."""

    kind: JobKind
    previous_offsets: list[OffsetRangeModel] | None = None
    offsets: list[OffsetRangeModel] | None = None
    criteria: CriteriaModel | None = None


class JobCommand(Closed):
    """One immutable step attempt dispatched by the Backend."""

    job_id: str
    run_id: str
    step: JobStep
    attempt_number: int = Field(ge=1, strict=True)
    input: JobInput

    @field_validator("job_id")
    @classmethod
    def _job_id(cls, value: str) -> str:
        """Require a canonical UUIDv7 job identity."""

        return _canonical_uuid(value, version=7, field="job_id")

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        """Require a canonical UUID run identity."""

        return _canonical_uuid(value, version=None, field="run_id")

    @model_validator(mode="after")
    def _input_matches_step(self) -> JobCommand:
        """Require exactly the input fields each step and kind consumes."""

        data = self.input
        provided = {name for name in ("previous_offsets", "offsets", "criteria") if getattr(data, name) is not None}
        if self.step == JobStep.SEAL_INPUT:
            expected = {"previous_offsets"} if data.kind == JobKind.INGEST else {"criteria"}
        elif self.step == JobStep.INGEST:
            if data.kind != JobKind.INGEST:
                raise ValueError("INGEST jobs belong to INGEST runs only")
            expected = {"offsets"}
        else:
            expected = {"offsets"} if data.kind == JobKind.INGEST else {"criteria"}
        if provided != expected:
            raise ValueError(f"{self.step} for {data.kind} requires exactly: {', '.join(sorted(expected))}")
        return self


class ControlCommand(Closed):
    """Ordered cancellation request; pause and resume happen in the Backend between steps."""

    action: Literal["cancel"]
    control_revision: int = Field(gt=0, strict=True)


class JobResult(BaseModel):
    """Counters and step output of a completed job."""

    counts: dict[str, int]
    output: dict
    preprocessing_version: str


class JobError(BaseModel):
    """Stable failure code without an internal traceback."""

    code: str
    message: str


class JobSnapshot(BaseModel):
    """Authoritative in-memory status of one accepted job."""

    job_id: str
    run_id: str
    step: JobStep
    attempt_number: int
    state: JobState
    accepted_at: str
    started_at: str | None
    finished_at: str | None
    progress: dict[str, int] | None
    result: JobResult | None
    error: JobError | None
    snapshot_revision: int
    control_revision: int


def _canonical_uuid(value: str, *, version: int | None, field: str) -> str:
    """Validate canonical lowercase UUID text, optionally of one version."""

    try:
        parsed = UUID(value)
    except ValueError as error:
        raise ValueError(f"{field} must be a canonical UUID") from error
    if str(parsed) != value or (version is not None and parsed.version != version):
        raise ValueError(f"{field} must be a canonical UUID{'v' + str(version) if version else ''}")
    return value
