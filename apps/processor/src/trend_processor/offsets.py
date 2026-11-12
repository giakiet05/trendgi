"""Kafka offset ranges and the watermark source used to seal ingest input."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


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
        """Serialize for JSON responses and MongoDB queries."""

        return {"topic": self.topic, "partition": self.partition, "start_offset": self.start_offset, "end_offset": self.end_offset}

    @classmethod
    def from_dict(cls, value: dict) -> OffsetRange:
        """Deserialize a range produced by `to_dict` or the job input schema.

        Args:
            value: Mapping with topic, partition, start_offset and end_offset.

        Returns:
            Offset range.
        """

        return cls(value["topic"], int(value["partition"]), int(value["start_offset"]), int(value["end_offset"]))


class OffsetSource(Protocol):
    """Read Kafka partition watermarks."""

    def watermarks(self, topics: tuple[str, ...]) -> dict[tuple[str, int], tuple[int, int]]:
        """Return `(low, high)` watermarks keyed by `(topic, partition)`."""
