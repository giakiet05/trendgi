"""Preserve confirmed poll results across collection and publication failures."""

from __future__ import annotations

from typing import Callable, Iterable, Protocol

from trend_contracts import HealthStatus, RawPostEvent, SourceHealthEvent

from scraper_shared.kafka import PublishError


class PollOutcome(Protocol):
    """Describe observed health and confirmed delivery counters for one poll."""

    status: HealthStatus
    targets_requested: int
    targets_failed: int
    items_published: int


class PollExecutionError(RuntimeError):
    """Report a safe failure while optionally retaining a confirmed poll outcome."""

    code = "POLL_FAILED"
    outcome: PollOutcome | None = None


class PollPublisher(Protocol):
    """Describe acknowledged raw and health publication without owning a client."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Return the acknowledged raw count, or raise PublishError."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Confirm the health event, or raise PublishError."""


def publish_poll[OutcomeT: PollOutcome](
    publisher: PollPublisher,
    records: list[RawPostEvent],
    health: SourceHealthEvent,
    make_outcome: Callable[[int], OutcomeT],
) -> OutcomeT:
    """Publish raw then health events and retain acknowledged counts on failure.

    make_outcome receives only broker-confirmed raw counts. Publication errors
    become safe execution errors with PUBLISH_FAILED and the observed outcome.
    """

    acknowledged = 0
    raw_confirmed = False
    try:
        acknowledged = publisher.publish_raw_posts(records)
        raw_confirmed = True
        publisher.publish_source_health(health)
    except PublishError as error:
        failure = PollExecutionError("Kafka could not confirm all poll events.")
        failure.code = "PUBLISH_FAILED"
        failure.outcome = make_outcome(acknowledged if raw_confirmed else error.acknowledged_count)
        raise failure from error
    return make_outcome(acknowledged)
