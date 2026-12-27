"""SEAL_INPUT: freeze the exact input of a run before any processing."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timezone

from trend_processor.offsets import OffsetRange, OffsetSource
from trend_processor.steps.base import StepContext, StepResult
from trend_processor.worker.schemas import JobInput, JobKind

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
    """Freeze ingest offsets or the reprocess window; the Backend stores the output."""

    def __init__(
        self,
        offsets: OffsetSource,
        topics: tuple[str, ...],
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        """Wire dependencies.

        Args:
            offsets: Kafka watermark source.
            topics: Raw topics consumed by ingest runs.
            clock: UTC time source.
        """

        self._offsets = offsets
        self._topics = topics
        self._clock = clock

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Return sealed offsets (INGEST), the reprocess window, or the evaluation time, always with `evaluated_at`.

        Args:
            job_input: Previous offsets and last successful crawls (INGEST), criteria (REPROCESS) or the requested time (EVALUATE).
            context: Job context.

        Returns:
            Counters and the sealed input as `output`; `evaluated_at` is the Processing stage's time T.
        """

        empty = {"partitions": 0, "records_sealed": 0, "expired_records": 0, "offset_resets": 0}
        if job_input.kind == JobKind.EVALUATE:
            return StepResult(empty, {"evaluated_at": _iso(job_input.evaluated_at)})
        evaluated_at = _iso(self._clock())
        if job_input.kind == JobKind.REPROCESS:
            return StepResult(empty, {"criteria": job_input.criteria.model_dump(mode="json"), "evaluated_at": evaluated_at})
        previous = [OffsetRange.from_dict(r.model_dump()) for r in job_input.previous_offsets or []]
        ranges, warnings = plan_offset_ranges(self._offsets.watermarks(self._topics), previous)
        if warnings["expired_records"] or warnings["offset_resets"]:
            logger.warning("sealed input skipped unavailable Kafka records",
                           extra={"run_id": context.run_id, "step": "SEAL_INPUT", "counts": warnings})
        counts = {"partitions": len(ranges), "records_sealed": sum(r.end_offset - r.start_offset for r in ranges if not r.is_empty), **warnings}
        # Recorded here so a retry judges source outages by the same times, even if a source recovered meanwhile.
        health = {} if job_input.source_last_success is None else {
            "source_last_success": {str(source): _iso(moment) for source, moment in sorted(job_input.source_last_success.items())}}
        return StepResult(counts, {"offsets": [r.to_dict() for r in ranges], "evaluated_at": evaluated_at, **health})


def _iso(value: datetime) -> str:
    """Format a timezone-aware time as UTC ISO-8601 with a `Z` suffix."""

    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
