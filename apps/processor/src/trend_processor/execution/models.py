"""Value types shared by the execution service, steps and storage."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RunKind(StrEnum):
    """What a processing run consumes."""

    INGEST = "INGEST"
    REPROCESS = "REPROCESS"


class RunStatus(StrEnum):
    """Aggregate status of a processing run."""

    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Step(StrEnum):
    """Preprocessing steps; each persists its output before it is considered done."""

    SEAL_INPUT = "SEAL_INPUT"
    INGEST = "INGEST"
    BUILD_DOCUMENTS = "BUILD_DOCUMENTS"


STEPS_BY_KIND: dict[RunKind, tuple[Step, ...]] = {
    RunKind.INGEST: (Step.SEAL_INPUT, Step.INGEST, Step.BUILD_DOCUMENTS),
    # Reprocess reads stored observations only; Kafka is not touched.
    RunKind.REPROCESS: (Step.SEAL_INPUT, Step.BUILD_DOCUMENTS),
}


@dataclass(frozen=True)
class OffsetRange:
    """Sealed half-open Kafka range `[start_offset, end_offset)` of one partition.

    Attributes:
        topic: Kafka topic.
        partition: Partition number.
        start_offset: First included offset.
        end_offset: First excluded offset; equal to start when the range is empty.
    """

    topic: str
    partition: int
    start_offset: int
    end_offset: int

    @property
    def is_empty(self) -> bool:
        """Return True when the range contains no records."""

        return self.end_offset <= self.start_offset

    def to_dict(self) -> dict:
        """Serialize for MongoDB storage."""

        return {"topic": self.topic, "partition": self.partition, "start_offset": self.start_offset, "end_offset": self.end_offset}

    @classmethod
    def from_dict(cls, value: dict) -> OffsetRange:
        """Deserialize a stored range.

        Args:
            value: Mapping produced by `to_dict`.

        Returns:
            Offset range.
        """

        return cls(value["topic"], int(value["partition"]), int(value["start_offset"]), int(value["end_offset"]))


class RunInProgressError(RuntimeError):
    """Another processing run already holds the module-wide lock."""


class StepOrderError(RuntimeError):
    """A step was requested before its predecessors completed or for the wrong run kind."""


class RunNotFoundError(LookupError):
    """The requested processing run does not exist."""
