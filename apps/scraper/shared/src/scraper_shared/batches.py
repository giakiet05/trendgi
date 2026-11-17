"""Publish bounded media-enriched batches while preserving confirmed poll progress."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from trend_contracts import RawPostEvent, SourceHealthEvent

from scraper_shared.control import paused_seconds
from scraper_shared.kafka import PublishError
from scraper_shared.media import MediaArchiver
from scraper_shared.outcomes import PollExecutionError, PollPublisher


@dataclass(slots=True)
class BatchCounters:
    """Count image references separately from newly uploaded physical bytes."""

    items_published: int = 0
    media_discovered: int = 0
    media_stored: int = 0
    media_failed: int = 0
    media_bytes_stored: int = 0
    items_media_incomplete: int = 0

    def snapshot(self) -> dict[str, int]:
        """Return a detached public snapshot for a thread-safe progress callback."""

        return {name: getattr(self, name) for name in self.__dataclass_fields__}


class PollBatches:
    """Deduplicate a poll and publish pages without retaining every item in RAM."""

    def __init__(self, publisher: PollPublisher, archiver: MediaArchiver | None, deadline: float, *, progress: Callable[[dict[str, int]], None] | None = None, make_outcome: Callable[[int], object] | None = None, batch_size: int = 50) -> None:
        """Bind injected publisher/archive dependencies; invalid batch sizes raise ValueError."""

        if not 1 <= batch_size <= 50:
            raise ValueError("Batch size must be between 1 and 50")
        self.publisher, self.archiver, self.deadline = publisher, archiver, deadline
        self.progress, self.batch_size = progress, batch_size
        self.make_outcome = make_outcome
        self.counts = BatchCounters()
        self._pause_origin = paused_seconds()
        self._target_pause_origin = paused_seconds()
        self._target_deadline: float | None = None
        self._seen: set[str] = set()
        self._pending: list[RawPostEvent] = []
        self._failure: PublishError | None = None

    @property
    def target_deadline(self) -> float | None:
        """Return the target deadline adjusted for completed pauses."""
        return None if self._target_deadline is None else self._target_deadline + paused_seconds() - self._target_pause_origin

    @target_deadline.setter
    def target_deadline(self, value: float | None) -> None:
        """Capture the pause origin of a newly observed target deadline."""
        self._target_deadline, self._target_pause_origin = value, paused_seconds()

    @property
    def degraded(self) -> bool:
        """Return whether enabled image archival observed failures or incomplete coverage."""

        return self.archiver is not None and bool(self.counts.media_failed or self.counts.items_media_incomplete)

    def add(self, event: RawPostEvent) -> None:
        """Queue one distinct item and flush at the configured batch bound."""

        if event["external_id"] in self._seen:
            return
        self._seen.add(event["external_id"])
        self._pending.append(event)
        if len(self._pending) >= self.batch_size:
            self.flush()

    def flush(self, deadline: float | None = None) -> None:
        """Enrich and confirm pending records; never retry a batch after an ambiguous write."""

        if self._failure is not None:
            self._raise_failure(self._failure)
        if not self._pending:
            return
        records, self._pending = self._pending, []
        deadline = deadline if deadline is not None else self.target_deadline
        if self.archiver is not None:
            self.counts.media_bytes_stored += self.archiver.archive(records, min(self.deadline + paused_seconds() - self._pause_origin, deadline) if deadline is not None else self.deadline + paused_seconds() - self._pause_origin)
        for event in records:
            content = event["content"]
            media = content.get("media") or []
            self.counts.media_discovered += len(media)
            self.counts.media_stored += sum(reference["status"] == "STORED" for reference in media)
            self.counts.media_failed += sum(reference["status"] == "FAILED" for reference in media)
            self.counts.items_media_incomplete += content.get("media_completeness", "UNKNOWN") != "COMPLETE"
        try:
            self.counts.items_published += self.publisher.publish_raw_posts(records)
        except PublishError as error:
            self.counts.items_published += error.acknowledged_count
            self._failure = error
            self._notify()
            self._raise_failure(error)
        self._notify()

    def _raise_failure(self, error: PublishError) -> None:
        """Attach aggregate counters when streaming fails before normal poll finalization."""

        failure = PollExecutionError("Kafka could not confirm all poll events.")
        failure.code = "PUBLISH_FAILED"
        if self.make_outcome is not None:
            failure.outcome = self.make_outcome(self.counts.items_published)
        raise failure from error

    def _notify(self) -> None:
        """Report immutable progress without sharing mutable counters across threads."""

        if self.progress is not None:
            self.progress(self.counts.snapshot())

    def finish(self, health: SourceHealthEvent, make_outcome: Callable[[int], object]) -> object:
        """Publish the final health event and preserve cumulative confirmed counts on error."""

        try:
            self.flush()
            self.publisher.publish_source_health(health)
        except PublishError as error:
            failure = PollExecutionError("Kafka could not confirm all poll events.")
            failure.code = "PUBLISH_FAILED"
            failure.outcome = make_outcome(self.counts.items_published)
            raise failure from error
        return make_outcome(self.counts.items_published)
