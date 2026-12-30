"""Orchestrate one authenticated Threads poll and publish its observed outcome."""

from __future__ import annotations

import json
import logging
import random
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol
from uuid import uuid7

from playwright.sync_api import Page
from scraper_shared.api.commands import (
    PollCommand,
    command_settings,
    prepare_command,
    profile_targets,
)
from scraper_shared.api.enrichment import validate_image_storage
from scraper_shared.batches import PollBatches
from scraper_shared.control import PollCancelled, controlled_sleep
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.ledger import TargetLedger
from scraper_shared.logging import log_event
from scraper_shared.media import MediaArchiver
from scraper_shared.targets import TargetOutcomes
from scraper_shared.validation import validate_raw_post, validate_source_health
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from threads_scraper.browser import open_browser, open_login_browser
from threads_scraper.collector import collect_feed, collect_keyword, collect_profile
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import (
    BrowserError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from threads_scraper.parser import utc_now
from threads_scraper.timeouts import Deadline

FEED_TARGETS = {"feed:for_you": "for_you", "feed:following": "following"}


def _browser_sessions(names: list[str], batch_size: int) -> list[list[str]]:
    """Split poll targets into separate browser sessions to bound Chromium memory growth.

    Feed targets always run in their own dedicated browser session because scrolling
    algorithmic feeds retains large DOM and media buffers. Non-feed targets (profiles
    and keywords) are split into chunks of ``batch_size`` when ``batch_size > 0``.

    @param names: Ordered target IDs for the poll.
    @param batch_size: Maximum consecutive non-feed targets per browser session; 0 disables chunking.
    @returns: Ordered target groups, each collected inside a fresh browser context.
    """

    sessions: list[list[str]] = []
    current: list[str] = []
    for name in names:
        if name in FEED_TARGETS:
            if current:
                sessions.append(current)
                current = []
            sessions.append([name])
            continue
        current.append(name)
        if batch_size > 0 and len(current) >= batch_size:
            sessions.append(current)
            current = []
    if current:
        sessions.append(current)
    return sessions


class EventPublisher(Protocol):
    """Describe acknowledged Kafka writes required by the Threads service."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Publish raw observations or raise a delivery failure."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Publish the observed health outcome or raise a delivery failure."""


@dataclass(frozen=True, slots=True)
class PollResult:
    """Return poll identity, source health, acknowledged item count, and target counts."""

    poll_id: str
    status: HealthStatus
    targets_requested: int
    targets_failed: int
    items_published: int
    output_dir: Path | None
    media_counts: dict[str, int] | None = None
    targets: list[dict[str, Any]] | None = None


def _write_jsonl(path: Path, records: Iterable[dict]) -> None:
    """Atomically mirror diagnostic records without exposing browser session data."""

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


class ThreadsScraperService:
    """Run profile and search collection through injectable browser and publisher boundaries."""

    def __init__(
        self, settings: ScraperSettings, seeds: dict[str, str], publisher: EventPublisher,
        logger: logging.Logger, *,
        browser_factory: Callable[[ScraperSettings, Deadline], AbstractContextManager[Page]] = open_browser,
        sleep: Callable[[float], None] = time.sleep,
        archiver: MediaArchiver | None = None,
        keywords: dict[str, str] | None = None,
        ledger: TargetLedger | None = None,
    ) -> None:
        """Bind runtime dependencies; browser lifetime remains inside each run_poll call.

        Args:
            ledger: Last completed poll per profile; known profiles only re-read recent posts. None reads
                the full `max_age_hours` window every time.
        """

        self._settings = settings
        self._seeds = seeds
        self._keywords = keywords or {}
        self._archiver = archiver
        self._publisher = publisher
        self._logger = logger
        self._browser_factory = browser_factory
        self._sleep = sleep
        self._ledger = ledger or TargetLedger(None)
        # Kept in memory: a restart costs at most one extra feed run.
        self._feed_started_at: float | None = None

    def session_signed_in(self) -> bool:
        """Report whether the persistent profile has a confirmed authentication marker."""

        return (self._settings.session_dir / ".authenticated").is_file()

    def open_login(self, timeout_seconds: float = 300.0) -> bool:
        """Open Threads login on the remote display and wait for operator verification.

        @param timeout_seconds: Maximum seconds to wait for authentication confirmation.
        @returns: True when login succeeded before the timeout.
        """

        return open_login_browser(self._settings, timeout_seconds)

    @property
    def target_names(self) -> set[str]:
        """Expose local profile, keyword, and optional feed IDs for standalone CLI selection."""

        return self._seeds.keys() | self._keywords.keys() | (FEED_TARGETS.keys() if self._settings.feed_enabled else set())

    def _feed_due(self, settings: ScraperSettings) -> bool:
        """Tell whether a poll should also read the feed.

        @param settings: Effective settings of the poll.
        @returns: False when the feed is disabled or its last run started less than
            `feed_interval_minutes` ago; an interval of 0 reads the feed in every poll.
        """

        if not settings.feed_enabled:
            return False
        if self._feed_started_at is None:
            return True
        return time.monotonic() - self._feed_started_at >= settings.feed_interval_minutes * 60

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate backend targets and freeze effective defaults before queueing."""

        prepared = prepare_command(command, Source.THREADS, self._settings)
        validate_image_storage(prepared, self._archiver)
        return prepared

    def run_poll(
        self, selected_targets: list[str] | None = None, output_root: Path | None = None,
        *, poll_id: str | None = None, command: PollCommand | None = None,
        progress: Callable[[dict[str, int]], None] | None = None,
    ) -> PollResult:
        """Collect configured handles, publish health even on auth failures, and return counters."""

        settings, seeds, keywords = self._settings, self._seeds, self._keywords
        if command is not None:
            command = self.prepare_command(command)
            settings = command_settings(settings, command, Source.THREADS)
            seeds, keywords = profile_targets(command)

        feed_names = ["feed:for_you"] if self._feed_due(settings) else []
        if selected_targets is not None:
            requested_names = list(dict.fromkeys(selected_targets))
            names = requested_names
        elif command is not None:
            # Backend snapshots require targets_requested == len(command.targets) and
            # targets_failed <= targets_requested, so scraper-local feed expansion must not
            # inflate command target counters.
            requested_names = list(dict.fromkeys([*seeds, *keywords]))
            names = list(dict.fromkeys([*requested_names, *feed_names]))
        else:
            requested_names = list(dict.fromkeys([*seeds, *keywords, *feed_names]))
            names = requested_names
        extra_feed_targets = set(names) - set(requested_names)
        requested_count = len(requested_names)
        known_targets = seeds.keys() | keywords.keys() | FEED_TARGETS.keys()
        if not names or set(names) - known_targets:
            raise ValueError("Threads poll requires known nonempty targets")
        poll_id = poll_id or str(uuid7())
        deadline = Deadline.after(settings.poll_timeout_seconds)
        started_at = datetime.now(timezone.utc)
        completed_names: list[str] = []
        log_event(self._logger, logging.INFO, "poll_started", source=Source.THREADS, poll_id=poll_id)
        events: dict[str, RawPostEvent] = {}
        failed = 0
        completed = 0
        outcomes = TargetOutcomes(requested_names, keywords, settings.seed_limit)
        feed_failed = False
        feed_completed = 0
        fatal: BrowserError | None = None
        archiver = self._archiver if command is None or settings.download_images else None
        batches = PollBatches(self._publisher, archiver, deadline.expires_at, progress=progress,
                              make_outcome=lambda count: PollResult(poll_id, HealthStatus.DEGRADED, requested_count, failed, count, None, batches.counts.snapshot()))

        def remember(event: RawPostEvent, target_deadline: float | None = None) -> None:
            """Deduplicate observations, stream bounded batches, and retain optional diagnostics."""

            if target_deadline is not None:
                batches.target_deadline = target_deadline
            events.setdefault(event["external_id"], event if output_root is not None else None)
            batches.add(event)

        try:
            with failure_scope("threads", "collection", poll_id=poll_id):
                for session_index, session_names in enumerate(_browser_sessions(names, settings.browser_restart_targets)):
                    deadline.remaining()
                    if session_index > 0:
                        if settings.delay_seconds:
                            controlled_sleep(deadline.timeout(random.uniform(settings.delay_seconds, settings.delay_seconds * 1.5)), self._sleep)  # noqa: S311 - pacing jitter, not security
                            deadline.remaining()
                        log_event(
                            self._logger, logging.INFO, "browser_restarted", source=Source.THREADS,
                            poll_id=poll_id, target_id=session_names[0],
                        )
                    with self._browser_factory(settings, deadline) as page:
                        for offset, name in enumerate(session_names):
                            deadline.remaining()
                            if offset > 0 and settings.delay_seconds:
                                controlled_sleep(deadline.timeout(random.uniform(settings.delay_seconds, settings.delay_seconds * 1.5)), self._sleep)  # noqa: S311 - pacing jitter, not security
                                deadline.remaining()
                            try:
                                if name in FEED_TARGETS:
                                    self._feed_started_at = time.monotonic()
                                    found = collect_feed(page, settings, feed=FEED_TARGETS[name], poll_deadline=deadline,
                                                         on_event=remember, on_batch=batches.flush, poll_id=poll_id)
                                elif name in keywords:
                                    found = collect_keyword(page, keywords[name], settings, poll_deadline=deadline, on_event=remember,
                                                            on_batch=batches.flush, poll_id=poll_id)
                                else:
                                    window = self._ledger.max_age_hours(name, settings.max_age_hours)
                                    if window != settings.max_age_hours:
                                        self._logger.info("target_window", extra={"source": Source.THREADS, "poll_id": poll_id,
                                                                                  "target_id": name, "window_hours": window})
                                    found = collect_profile(page, name, replace(settings, max_age_hours=window), poll_deadline=deadline,
                                                            on_event=remember, on_batch=batches.flush, poll_id=poll_id)
                                for event in found:
                                    validate_raw_post(event)
                                    remember(event)
                                deadline.remaining()
                            except CrawlTimeoutError as error:
                                for event in error.events:
                                    validate_raw_post(event)
                                    remember(event)
                                outcomes.fail(name, error.code, error.events)
                                if error.code == "POLL_TIMEOUT":
                                    raise
                                if name in extra_feed_targets:
                                    feed_failed = True
                                else:
                                    failed += 1
                                log_event(
                                    self._logger, logging.WARNING, "target_timed_out", source=Source.THREADS,
                                    poll_id=poll_id, target_id=name, error_code=error.code, item_count=len(error.events),
                                )
                            except TargetUnavailableError as error:
                                outcomes.fail(name, error.code)
                                if name in extra_feed_targets:
                                    feed_failed = True
                                else:
                                    failed += 1
                                log_event(
                                    self._logger, logging.ERROR, "target_failed", source=Source.THREADS,
                                    poll_id=poll_id, target_id=name, error_code=error.code,
                                )
                            except BrowserError as error:
                                outcomes.fail(name, error.code)
                                raise
                            else:
                                outcomes.complete(name, found)
                                if name in extra_feed_targets:
                                    feed_completed += 1
                                else:
                                    completed += 1
                                completed_names.append(name)
                                log_event(
                                    self._logger, logging.INFO, "target_completed", source=Source.THREADS,
                                    poll_id=poll_id, target_id=name, item_count=len(found),
                                )
            deadline.remaining()
        except PollCancelled:
            batches.flush()
            raise
        except BrowserError as error:
            log_failure(error, source="threads", stage="collection", poll_id=poll_id)
            fatal = error
            failed = outcomes.failed
            log_event(
                self._logger, logging.ERROR, "collection_failed", source=Source.THREADS,
                poll_id=poll_id, error_code=error.code,
            )

        batches.flush()
        health_status = HealthStatus.DOWN if (completed + feed_completed) == 0 and not events else (
            HealthStatus.DEGRADED if failed or feed_failed or fatal is not None or batches.degraded else HealthStatus.HEALTHY
        )
        observed_at = utc_now()
        health = SourceHealthEvent(
            schema_version=SOURCE_HEALTH_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.THREADS,
            observed_at=observed_at, status=health_status,
        )
        if health_status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)
        records = [event for event in events.values() if event is not None]
        output_dir = output_root / poll_id if output_root is not None else None
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-threads.jsonl", records)
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        result = batches.finish(health,
                                lambda count: PollResult(poll_id, health_status, requested_count, failed, count, output_dir, batches.counts.snapshot(), outcomes.snapshot()))
        acknowledged = result.items_published
        # Recorded only after delivery: a profile whose posts failed to publish keeps its full window.
        self._ledger.record([name for name in completed_names if name not in keywords and name not in FEED_TARGETS], started_at)
        log_event(
            self._logger, logging.INFO if health_status is HealthStatus.HEALTHY else logging.WARNING,
            "poll_completed", source=Source.THREADS, poll_id=poll_id,
            item_count=acknowledged, error_code=fatal.code if fatal else None,
        )
        if fatal is not None:
            fatal.outcome = result
            raise fatal
        return result
