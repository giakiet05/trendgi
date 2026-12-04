"""Orchestrate one YouTube poll without database state or cross-poll deduplication."""

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Protocol
from uuid import uuid7

from scraper_shared.api.commands import (
    PollCommand,
    SeedTarget,
    command_settings,
    prepare_command,
    profile_targets,
)
from scraper_shared.api.enrichment import poll_transcripts, validate_image_storage
from scraper_shared.batches import PollBatches
from scraper_shared.control import PollCancelled, controlled_sleep
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.logging import log_event
from scraper_shared.media import MediaArchiver
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.validation import validate_raw_post, validate_source_health
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from youtube_scraper.collector import ApiClient, collect_keyword, collect_seed
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import (
    CrawlTimeoutError,
    TargetUnavailableError,
    YouTubeError,
)
from youtube_scraper.parser import utc_now
from youtube_scraper.timeouts import Deadline


class EventPublisher(Protocol):
    """Describe acknowledged raw and health writes shared with the other scrapers."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Publish observations or raise an unconfirmed Kafka delivery failure."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Publish the observed source outcome or raise a delivery failure."""


@dataclass(frozen=True, slots=True)
class PollResult:
    """Return the result shape consumed by the common private command worker."""

    poll_id: str
    status: HealthStatus
    targets_requested: int
    targets_failed: int
    items_published: int
    output_dir: Path | None
    media_counts: dict[str, int] | None = None


def _write_jsonl(path: Path, records: Iterable[dict]) -> None:
    """Atomically mirror public observations without API credentials or request URLs."""

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid7()}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as output:
            for record in records:
                output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
        temporary.replace(path)
    except OSError:
        temporary.unlink(missing_ok=True)
        raise


class YouTubeScraperService:
    """Coordinate injectable API/publisher boundaries under one global collection budget."""

    def __init__(
        self, settings: ScraperSettings, seeds: dict[str, dict[str, str]], client: ApiClient,
        publisher: EventPublisher, logger: logging.Logger, *, keywords: dict[str, str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        archiver: MediaArchiver | None = None,
        transcript_factory: Callable[[], TranscriptEnricher] | None = None,
    ) -> None:
        """Bind settings and dependencies; do not contact YouTube or Kafka during construction."""

        self._settings = settings
        self._seeds = seeds
        self._client = client
        self._archiver = archiver
        self._transcript_factory = transcript_factory
        self._publisher = publisher
        self._logger = logger
        self._keywords = keywords or {}
        self._sleep = sleep

    @property
    def target_names(self) -> set[str]:
        """Expose local channel and keyword IDs for standalone CLI selection."""

        return self._seeds.keys() | self._keywords.keys()

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate backend targets and freeze effective defaults before queueing."""

        prepared = prepare_command(command, Source.YOUTUBE, self._settings)
        validate_image_storage(prepared, self._archiver)
        return prepared

    def run_poll(
        self, selected_targets: list[str] | None = None, output_root: Path | None = None,
        *, poll_id: str | None = None, command: PollCommand | None = None,
        progress: Callable[[dict[str, int]], None] | None = None,
    ) -> PollResult:
        """Publish deduplicated observations and health, retaining partial data on failures."""

        settings, seeds, keywords = self._settings, self._seeds, self._keywords
        if command is not None:
            command = self.prepare_command(command)
            settings = command_settings(settings, command, Source.YOUTUBE)
            seeds, keywords = profile_targets(command)
            seeds = {target.target_key: {"channel_id": target.target_key, "name": target.display_name,
                     "group": target.channel_config.group if target.channel_config is not None else ""}
                     for target in command.targets if isinstance(target, SeedTarget)}
        client = self._client.with_timeout(settings.request_timeout_seconds) if command is not None else self._client

        names = list(dict.fromkeys(selected_targets if selected_targets is not None else [*seeds, *keywords]))
        if not names or set(names) - (seeds.keys() | keywords.keys()):
            raise ValueError("YouTube poll requires known nonempty targets")
        poll_id = poll_id or str(uuid7())
        deadline = Deadline.after(settings.poll_timeout_seconds)
        transcripts = poll_transcripts(self._transcript_factory, enabled=settings.fetch_transcript if command is not None else None)
        log_event(self._logger, logging.INFO, "poll_started", source=Source.YOUTUBE, poll_id=poll_id)
        events: dict[str, RawPostEvent] = {}
        failed = completed = 0
        fatal: YouTubeError | None = None
        archiver = self._archiver if command is None or settings.download_images else None
        batches = PollBatches(self._publisher, archiver, deadline.expires_at, progress=progress,
                              make_outcome=lambda count: PollResult(poll_id, HealthStatus.DEGRADED, len(names), failed, count, None, batches.counts.snapshot()))

        def remember(event: RawPostEvent, target_deadline: float | None = None) -> None:
            """Deduplicate observations, stream bounded batches, and retain optional diagnostics."""

            if target_deadline is not None:
                batches.target_deadline = target_deadline
            events.setdefault(event["external_id"], event if output_root is not None else None)
            batches.add(event)

        try:
            for index, name in enumerate(names):
                deadline.remaining()
                if index and settings.delay_seconds:
                    controlled_sleep(deadline.timeout(settings.delay_seconds), self._sleep)
                    deadline.remaining()
                try:
                    with failure_scope("youtube", "collection", poll_id=poll_id, target_id=name):
                        found = (
                            collect_keyword(client, keywords[name], settings, poll_deadline=deadline, on_event=remember, on_batch=batches.flush, transcripts=transcripts)
                            if name in keywords else collect_seed(client, name, settings, poll_deadline=deadline, on_event=remember, on_batch=batches.flush, transcripts=transcripts)
                        )
                except YouTubeError as error:
                    for event in error.events:
                        validate_raw_post(event)
                        remember(event)
                    if not isinstance(error, TargetUnavailableError) and not (
                        isinstance(error, CrawlTimeoutError) and error.code == "TARGET_TIMEOUT"
                    ):
                        raise
                    failed += 1
                    log_event(self._logger, logging.WARNING, "target_failed", source=Source.YOUTUBE, poll_id=poll_id, target_id=name, error_code=error.code, item_count=len(error.events))
                else:
                    for event in found:
                        validate_raw_post(event)
                        remember(event)
                    deadline.remaining()
                    completed += 1
                    log_event(self._logger, logging.INFO, "target_completed", source=Source.YOUTUBE, poll_id=poll_id, target_id=name, item_count=len(found))
        except PollCancelled:
            batches.flush()
            raise
        except YouTubeError as error:
            log_failure(error, source="youtube", stage="collection", poll_id=poll_id)
            fatal = error
            failed = len(names) - completed
            log_event(self._logger, logging.ERROR, "collection_failed", source=Source.YOUTUBE, poll_id=poll_id, error_code=error.code)
        batches.flush()
        status = HealthStatus.DOWN if not completed and not events else (
            HealthStatus.DEGRADED if failed or fatal or batches.degraded else HealthStatus.HEALTHY
        )
        observed_at = utc_now()
        health = SourceHealthEvent(schema_version=SOURCE_HEALTH_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.YOUTUBE, observed_at=observed_at, status=status)
        if status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)
        output_dir = output_root / poll_id if output_root is not None else None
        records = [event for event in events.values() if event is not None]
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-youtube.jsonl", records)
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        result = batches.finish(health,
                                lambda count: PollResult(poll_id, status, len(names), failed, count, output_dir, batches.counts.snapshot()))
        acknowledged = result.items_published
        log_event(self._logger, logging.INFO if status is HealthStatus.HEALTHY else logging.WARNING, "poll_completed", source=Source.YOUTUBE, poll_id=poll_id, item_count=acknowledged, error_code=fatal.code if fatal else None)
        if fatal:
            fatal.outcome = result
            raise fatal
        return result
