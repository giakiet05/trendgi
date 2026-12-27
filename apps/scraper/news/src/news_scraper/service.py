"""Orchestrate one News poll from configured RSS seeds to Kafka."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Protocol
from uuid import uuid7
from xml.etree import ElementTree

from scraper_shared.api.commands import (
    PollCommand,
    SeedTarget,
    command_settings,
    prepare_command,
)
from scraper_shared.control import checkpoint
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.kafka import PublishError
from scraper_shared.logging import log_event
from scraper_shared.outcomes import PollExecutionError
from scraper_shared.recency import is_older, published_cutoff
from scraper_shared.validation import validate_raw_post, validate_source_health
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from news_scraper.collector import FeedResult, collect_publisher, discover_feed_urls
from news_scraper.config import PublisherSeed, ScraperSettings
from news_scraper.ledger import ArticleLedger


class EventPublisher(Protocol):
    """Describe the Kafka publishing surface required by the News service."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Publish raw post events and return the acknowledged count."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Publish the final observed source health event."""


@dataclass(frozen=True, slots=True)
class PollResult:
    """Summarize one completed News collection and publication attempt."""

    poll_id: str
    status: HealthStatus
    publishers_requested: int
    publishers_failed: int
    feeds_discovered: int
    feeds_collected: int
    feed_failures: int
    item_occurrences: int
    items_published: int
    output_dir: Path | None

    @property
    def targets_requested(self) -> int:
        """Expose the common command counter for requested News publishers."""

        return self.publishers_requested

    @property
    def targets_failed(self) -> int:
        """Expose the common command counter for failed News publishers."""

        return self.publishers_failed


DEGRADED_FEED_FAILURE_RATIO = 0.10
MIN_FEEDS_FOR_RATIO_TOLERANCE = 10


def classify_poll_health(
    *,
    feeds_collected: int,
    feeds_discovered: int,
    publishers_failed: int,
    feed_failures: int,
) -> HealthStatus:
    """Classify overall News poll health while tolerating minor isolated RSS failures on large polls (plan v0.9.18).

    Args:
        feeds_collected: Number of RSS feeds successfully collected.
        feeds_discovered: Total RSS feeds discovered across all publishers.
        publishers_failed: Number of publishers with zero collected feeds.
        feed_failures: Number of individual RSS feed fetch/parse failures.

    Returns:
        `DOWN` when no feeds succeeded, `DEGRADED` when any publisher failed or feed failures exceed 10%
        (or any failure occurs on small polls of fewer than 10 feeds), otherwise `HEALTHY`.
    """

    if feeds_collected == 0:
        return HealthStatus.DOWN
    if publishers_failed > 0:
        return HealthStatus.DEGRADED
    if feed_failures > 0 and (
        feeds_discovered < MIN_FEEDS_FOR_RATIO_TOLERANCE
        or (feed_failures / feeds_discovered) > DEGRADED_FEED_FAILURE_RATIO
    ):
        return HealthStatus.DEGRADED
    return HealthStatus.HEALTHY


def _utc_now() -> datetime:
    """Return the current timezone-aware UTC time."""

    return datetime.now(timezone.utc)


def _new_id() -> str:
    """Generate a UUIDv7 identity for a poll or health observation."""

    return str(uuid7())


def _utc_iso(value: datetime) -> str:
    """Format one timezone-aware time as UTC ISO 8601."""

    if value.tzinfo is None:
        raise ValueError("timestamp has no timezone")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write_jsonl(path: Path, records: Iterable[dict[str, object]]) -> None:
    """Atomically write compact UTF-8 JSON lines for a diagnostic poll mirror."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid7()}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            for record in records:
                output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


def _append_jsonl(path: Path, records: Iterable[RawPostEvent]) -> None:
    """Append a fully acknowledged feed batch to the optional diagnostic mirror.

    Closing the file flushes each feed; OSError propagates to the service.
    This diagnostic file is not a durable replay queue.
    """
    with path.open("a", encoding="utf-8") as output:
        for record in records:
            output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n")


class NewsScraperService:
    """Collect selected publishers, mirror test artifacts, and publish Kafka events."""

    def __init__(
        self,
        settings: ScraperSettings,
        seeds: dict[str, PublisherSeed],
        publisher: EventPublisher,
        logger: logging.Logger,
        clock: Callable[[], datetime] = _utc_now,
        id_factory: Callable[[], str] = _new_id,
        ledger: ArticleLedger | None = None,
    ) -> None:
        """Bind validated configuration and replaceable external boundaries.

        Without a `ledger`, published articles are remembered only while this service lives.
        """

        self._settings = settings
        self._seeds = seeds
        self._publisher = publisher
        self._logger = logger
        self._clock = clock
        self._id_factory = id_factory
        self._ledger = ledger or ArticleLedger()

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate backend targets and freeze effective defaults before queueing."""

        return prepare_command(command, Source.NEWS, self._settings)

    def run_poll(
        self,
        selected_publishers: list[str] | None = None,
        output_root: Path | None = None,
        *,
        poll_id: str | None = None,
        command: PollCommand | None = None,
        progress: Callable[[dict[str, int]], None] | None = None,
    ) -> PollResult:
        """Execute one bounded poll and publish raw plus health events."""

        settings, seeds = self._settings, self._seeds
        if command is not None:
            command = self.prepare_command(command)
            settings = command_settings(settings, command, Source.NEWS)
            seeds = {target.target_key: PublisherSeed(
                name=target.target_key, publisher_id=target.channel_config.publisher_id,
                publisher_name=target.display_name, rss_index_url=target.channel_config.rss_index_url,
                feed_urls=target.channel_config.feed_urls, default_timezone=target.channel_config.default_timezone,
                feed_path_prefixes=target.channel_config.feed_path_prefixes,
            ) for target in command.targets if isinstance(target, SeedTarget)}

        selected_names = list(dict.fromkeys(selected_publishers or seeds.keys()))
        unknown = sorted(set(selected_names) - seeds.keys())
        if unknown:
            raise ValueError(f"Unknown News publisher seeds: {', '.join(unknown)}")
        if not selected_names:
            raise ValueError("At least one News publisher seed is required")

        poll_id = poll_id or self._id_factory()
        # RSS feeds keep weeks of articles; Processing only reads the last cluster window, so older items
        # are not republished every poll. Items without a parseable date are kept.
        started_at = self._clock()
        cutoff = published_cutoff(settings.max_age_hours, started_at)
        skipped_old = skipped_unchanged = 0
        log_event(self._logger, logging.INFO, "poll_started", source="news", poll_id=poll_id)
        seen: set[str] = set()
        publishers_failed = feeds_discovered = feeds_collected = feed_failures = item_occurrences = 0
        acknowledged = 0
        output_dir = output_root / poll_id if output_root is not None else None
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-news.jsonl", [])

        def outcome(count: int, status: HealthStatus = HealthStatus.DEGRADED) -> PollResult:
            """Freeze confirmed aggregate counters without counting untouched targets as failures."""
            return PollResult(poll_id, status, len(selected_names), publishers_failed, feeds_discovered,
                              feeds_collected, feed_failures, item_occurrences, count, output_dir)

        def notify() -> None:
            """Expose only cumulative Kafka acknowledgments to the poll manager."""
            if progress is not None:
                progress({"items_published": acknowledged})

        def publish_feed(feed: FeedResult) -> None:
            """Publish new or edited canonical URLs immediately and retain no feed content afterward.

            The earliest completed feed wins discovery metadata. Validation,
            delivery and diagnostic write failures stop the run with confirmed
            counters; ambiguous delivery is never retried inside this run. Such a batch stays out of the
            ledger, so the next run publishes all of it again.
            """
            nonlocal acknowledged, feeds_collected, item_occurrences, skipped_old, skipped_unchanged
            feeds_collected += 1
            item_occurrences += len(feed.events)
            records: list[RawPostEvent] = []
            unchanged: list[RawPostEvent] = []
            try:
                for event in feed.events:
                    if is_older(event.get("published_at"), cutoff):
                        skipped_old += 1
                        continue
                    validate_raw_post(event)
                    identity = event["external_id"]
                    if identity not in seen:
                        seen.add(identity)
                        (unchanged if self._ledger.is_published(event) else records).append(event)
            except ValueError as error:
                log_failure(error, source="news", stage="parse", poll_id=poll_id, target_id=feed.url, error_code="INVALID_EVENT")
                failure = PollExecutionError("News feed events failed validation.")
                failure.code, failure.outcome = "INVALID_EVENT", outcome(acknowledged)
                raise failure from error
            skipped_unchanged += len(unchanged)
            self._ledger.record(unchanged, started_at, aged_by_publication=cutoff is not None)
            if not records:
                notify()
                return
            try:
                acknowledged += self._publisher.publish_raw_posts(records)
            except PublishError as error:
                log_failure(error, source="news", stage="publish", poll_id=poll_id, target_id=feed.url, error_code="PUBLISH_FAILED")
                acknowledged += error.acknowledged_count
                notify()
                failure = PollExecutionError("Kafka could not confirm all News feed items.")
                failure.code, failure.outcome = "PUBLISH_FAILED", outcome(acknowledged)
                raise failure from error
            self._ledger.record(records, started_at, aged_by_publication=cutoff is not None)
            notify()
            if output_dir is not None:
                try:
                    _append_jsonl(output_dir / "raw-news.jsonl", records)
                except OSError as error:
                    log_failure(error, source="news", stage="output", poll_id=poll_id, target_id=feed.url, error_code="OUTPUT_WRITE_FAILED")
                    failure = PollExecutionError("News could not write its diagnostic mirror.")
                    failure.code, failure.outcome = "OUTPUT_WRITE_FAILED", outcome(acknowledged)
                    raise failure from error
            log_event(self._logger, logging.INFO, "feed_published", source="news", poll_id=poll_id,
                      target_id=feed.url, item_count=len(records))

        try:
            for name in selected_names:
                checkpoint()
                seed = seeds[name]
                try:
                    with failure_scope("news", "discovery", poll_id=poll_id, target_id=name, timeout_seconds=settings.http_timeout_seconds):
                        feed_urls = discover_feed_urls(seed, settings.http_timeout_seconds)
                except (OSError, ValueError, ElementTree.ParseError) as error:
                    publishers_failed += 1
                    log_event(self._logger, logging.ERROR, "publisher_failed", source="news", poll_id=poll_id,
                              target_id=name, error_code=type(error).__name__)
                    continue
                feeds_discovered += len(feed_urls)
                checkpoint()
                with failure_scope("news", "collection", poll_id=poll_id, target_id=name):
                    result = collect_publisher(seed, feed_urls, settings.limit_per_feed, settings.http_timeout_seconds,
                                               settings.workers, self._logger, poll_id, on_feed=publish_feed)
                feed_failures += result.feed_failures
                checkpoint()
                if result.feeds_collected == 0:
                    publishers_failed += 1
        finally:
            # Also after a failure or cancellation: articles Kafka already confirmed must not be sent again.
            self._ledger.save(started_at, settings.max_age_hours)

        checkpoint()
        status = classify_poll_health(
            feeds_collected=feeds_collected,
            feeds_discovered=feeds_discovered,
            publishers_failed=publishers_failed,
            feed_failures=feed_failures,
        )

        observed_at = _utc_iso(self._clock())
        health = SourceHealthEvent(
            schema_version=SOURCE_HEALTH_SCHEMA_VERSION,
            event_id=self._id_factory(),
            source=Source.NEWS,
            observed_at=observed_at,
            status=status,
        )
        if status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)

        if output_dir is not None:
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        try:
            self._publisher.publish_source_health(health)
        except PublishError as error:
            failure = PollExecutionError("Kafka could not confirm the News health event.")
            failure.code, failure.outcome = "PUBLISH_FAILED", outcome(acknowledged, status)
            raise failure from error
        result = outcome(acknowledged, status)
        if skipped_old:
            log_event(self._logger, logging.INFO, "old_items_skipped", source="news", poll_id=poll_id, item_count=skipped_old)
        if skipped_unchanged:
            log_event(self._logger, logging.INFO, "unchanged_items_skipped", source="news", poll_id=poll_id, item_count=skipped_unchanged)
        items_published = result.items_published
        log_event(
            self._logger,
            logging.INFO if status is HealthStatus.HEALTHY else logging.WARNING,
            "poll_completed",
            source="news",
            poll_id=poll_id,
            error_code=None if status is HealthStatus.HEALTHY else status.value,
            item_count=items_published,
        )
        return result
