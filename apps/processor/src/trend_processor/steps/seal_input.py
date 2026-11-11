"""SEAL_INPUT: freeze the exact input of a run before any processing."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from trend_processor.execution.models import OffsetRange, RunKind
from trend_processor.execution.ports import OffsetSource, RunRepository

logger = logging.getLogger("trend_processor.steps.seal_input")


def plan_offset_ranges(
    watermarks: Mapping[tuple[str, int], tuple[int, int]],
    previous: list[OffsetRange],
) -> tuple[list[OffsetRange], dict[str, int]]:
    """Plan the next half-open range of every partition.

    Each partition continues from the end of the last completed ingest run, or
    from the low watermark the first time. Records that expired from Kafka
    before being ingested are skipped and counted; a previous end beyond the
    high watermark (topic recreated) restarts from the low watermark.

    Args:
        watermarks: `(low, high)` per `(topic, partition)`.
        previous: Ranges of the last completed ingest run.

    Returns:
        Planned ranges and warning counters (`expired_records`, `offset_resets`).
    """

    previous_end = {(r.topic, r.partition): r.end_offset for r in previous}
    warnings = {"expired_records": 0, "offset_resets": 0}
    ranges = []
    for (topic, partition), (low, high) in sorted(watermarks.items()):
        start = previous_end.get((topic, partition), low)
        if start < low:
            warnings["expired_records"] += low - start
            start = low
        elif start > high:
            warnings["offset_resets"] += 1
            start = low
        ranges.append(OffsetRange(topic, partition, start, high))
    return ranges, warnings


class SealInputStep:
    """Persist the sealed input of a run; a sealed run is never re-sealed."""

    def __init__(
        self,
        runs: RunRepository,
        offsets: OffsetSource,
        topics: tuple[str, ...],
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        """Wire dependencies.

        Args:
            runs: Run persistence.
            offsets: Kafka watermark source.
            topics: Raw topics consumed by ingest runs.
            clock: UTC time source.
        """

        self._runs = runs
        self._offsets = offsets
        self._topics = topics
        self._clock = clock

    def __call__(self, run: dict) -> dict:
        """Seal offsets (INGEST) or the selection time (REPROCESS).

        Args:
            run: Current run document.

        Returns:
            Counters: partitions, records_sealed, expired_records, offset_resets.
        """

        sealed = run["input"]["sealed_at"] is not None
        if run["kind"] == RunKind.REPROCESS.value:
            if not sealed:
                self._runs.update(run["_id"], {"input.sealed_at": self._clock()})
            return {"partitions": 0, "records_sealed": 0, "expired_records": 0, "offset_resets": 0}

        if sealed:
            # A retry after a crash between sealing and attempt bookkeeping must reuse the same input.
            ranges = [OffsetRange.from_dict(value) for value in run["input"]["offsets"]]
            warnings = {"expired_records": 0, "offset_resets": 0}
        else:
            previous = self._runs.last_completed_ranges(RunKind.INGEST)
            ranges, warnings = plan_offset_ranges(self._offsets.watermarks(self._topics), previous)
            self._runs.update(run["_id"], {
                "input.offsets": [r.to_dict() for r in ranges],
                "input.sealed_at": self._clock(),
            })
        if warnings["expired_records"] or warnings["offset_resets"]:
            logger.warning("sealed input skipped unavailable Kafka records",
                           extra={"run_id": run["_id"], "step": "SEAL_INPUT", "counts": warnings})
        return {
            "partitions": len(ranges),
            "records_sealed": sum(r.end_offset - r.start_offset for r in ranges if not r.is_empty),
            **warnings,
        }
