"""Orchestrate one public TikTok poll and publish its observed outcome."""

from __future__ import annotations

import json
import logging
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol, TypeVar
from uuid import uuid7

from playwright.sync_api import Page
from scraper_shared.api.commands import (
    PollCommand,
    command_settings,
    prepare_command,
    profile_targets,
)
from scraper_shared.api.enrichment import poll_transcripts, validate_image_storage
from scraper_shared.batches import PollBatches
from scraper_shared.control import PollCancelled
from scraper_shared.diagnostics import failure_scope, log_failure
from scraper_shared.ledger import TargetLedger
from scraper_shared.logging import log_event
from scraper_shared.media import MediaArchiver
from scraper_shared.outcomes import PollExecutionError
from scraper_shared.targets import TargetOutcomes
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.validation import validate_raw_post, validate_source_health
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from tiktok_scraper.browser import PersistentBrowserRuntime
from tiktok_scraper.browsing import BrowsingController
from tiktok_scraper.collector import collect_keyword, collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import (
    BrowserError,
    CrawlTimeoutError,
    RateLimitedError,
    SearchResultsUnverifiedError,
    TargetUnavailableError,
)
from tiktok_scraper.pacing import DelaySampler, random_between, sample_between
from tiktok_scraper.parser import utc_now
from tiktok_scraper.timeouts import Deadline

# Pause after one 429 that still left its target complete, as a share of `rate_limit_pause_seconds` (60 s by
# default). The page's own retry often succeeds within seconds, so the limit is short and a full rest costs
# more than it saves; 60 s is still about three normal pauses between targets.
RATE_LIMIT_SLOWDOWN_SHARE = 0.5


class EventPublisher(Protocol):
    """Describe acknowledged Kafka writes required by the TikTok service."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Publish raw observations or raise a delivery failure."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Publish the observed health outcome or raise a delivery failure."""


ResultT = TypeVar("ResultT")


class BrowserRuntime(Protocol):
    """Describe a browser owner that serializes Playwright operations."""

    def start(self) -> None:
        """Start the retained browser resources."""

    def run(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Execute an operation with the runtime-owned page."""

    def close(self) -> None:
        """Release the retained browser resources."""

    def replace_page(self, page: Page, budget: Deadline, *, discard_challenge: bool = False) -> Page:
        """Replace the owned page on its thread while retaining the browser context."""


class PollScopedBrowserRuntime:
    """Adapt the legacy context-manager boundary for deterministic offline tests."""

    def __init__(
        self, settings: ScraperSettings,
        browser_factory: Callable[[ScraperSettings, Deadline], AbstractContextManager[Page]],
    ) -> None:
        """Store the test browser factory without opening a browser."""

        self._settings = settings
        self._browser_factory = browser_factory

    def start(self) -> None:
        """Keep startup side-effect free for injected poll-scoped test browsers."""

    def run(self, budget: Deadline, operation: Callable[[Page], ResultT]) -> ResultT:
        """Open the injected browser for one operation and close it afterwards."""

        with self._browser_factory(self._settings, budget) as page:
            return operation(page)

    def close(self) -> None:
        """Release no resources because each injected operation owns its context."""

    def replace_page(self, page: Page, budget: Deadline, *, discard_challenge: bool = False) -> Page:
        """Replace a test-factory page within its context without closing unrelated pages."""

        budget.remaining()
        replacement = page.context.new_page()
        page.close()
        return replacement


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
    rate_limit_pauses: int = 0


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


class TikTokScraperService:
    """Run profile and search collection through injectable browser and publisher boundaries."""

    def __init__(
        self, settings: ScraperSettings, seeds: dict[str, str], publisher: EventPublisher,
        logger: logging.Logger, *,
        browser_factory: Callable[[ScraperSettings, Deadline], AbstractContextManager[Page]] | None = None,
        browser_runtime: BrowserRuntime | None = None,
        sleep: Callable[[float], None] = time.sleep,
        sampler: DelaySampler = random_between,
        keywords: dict[str, str] | None = None,
        archiver: MediaArchiver | None = None,
        transcript_factory: Callable[[], TranscriptEnricher] | None = None,
        ledger: TargetLedger | None = None,
    ) -> None:
        """Bind runtime dependencies while keeping seed and keyword polls independent.

        Args:
            ledger: Last completed poll per profile; known profiles only re-read recent videos. None reads
                the full `max_age_hours` window every time.
        """

        self._settings = settings
        self._seeds = seeds
        self._keywords = keywords or {}
        self._archiver = archiver
        self._transcript_factory = transcript_factory
        self._publisher = publisher
        self._logger = logger
        if browser_factory is not None and browser_runtime is not None:
            raise ValueError("Provide browser_factory or browser_runtime, not both")
        self._browser_runtime = browser_runtime or (
            PollScopedBrowserRuntime(settings, browser_factory)
            if browser_factory is not None else PersistentBrowserRuntime(settings, logger)
        )
        self._sleep = sleep
        self._sampler = sampler
        self._ledger = ledger or TargetLedger(None)
        # Profiles that showed no videos although the same session collected another profile afterwards: the
        # profile was at fault, not the session. Kept in memory; a restart only costs one extra recovery.
        self._broken_profiles: set[str] = set()

    @property
    def target_names(self) -> set[str]:
        """Expose local profile and keyword IDs for standalone CLI selection."""

        return self._seeds.keys() | self._keywords.keys()

    def start(self) -> None:
        """Start and retain the browser runtime for the service lifetime."""

        self._browser_runtime.start()

    def close(self) -> None:
        """Close the browser runtime during service shutdown."""

        self._browser_runtime.close()

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate backend targets and freeze effective defaults before queueing."""

        prepared = prepare_command(command, Source.TIKTOK, self._settings)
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
            settings = command_settings(settings, command, Source.TIKTOK)
            seeds, keywords = profile_targets(command)

        names = list(dict.fromkeys(
            selected_targets if selected_targets is not None else [*seeds, *keywords],
        ))
        if not names or set(names) - (seeds.keys() | keywords.keys()):
            raise ValueError("TikTok poll requires known nonempty targets")
        poll_id = poll_id or str(uuid7())
        if Path(poll_id).name != poll_id or poll_id in {".", ".."}:
            raise ValueError("TikTok poll identity must be a safe path component")
        deadline = Deadline.after(settings.poll_timeout_seconds)
        transcripts = poll_transcripts(self._transcript_factory, enabled=settings.fetch_transcript if command is not None else None)
        started_at = datetime.now(timezone.utc)
        log_event(self._logger, logging.INFO, "poll_started", source=Source.TIKTOK, poll_id=poll_id)
        events: dict[str, RawPostEvent] = {}
        failed = 0
        completed = 0
        rate_limit_pauses = 0
        rate_limit_slowdowns = 0
        outcomes = TargetOutcomes(names, keywords, settings.seed_limit)
        fatal: BrowserError | None = None
        report = {name: {"target_id": name, "state": "NOT_ATTEMPTED", "attempts": []} for name in names}
        report_path = settings.report_root / poll_id / "target-outcomes.jsonl"
        report_available = True
        archiver = self._archiver if command is None or settings.download_images else None
        batches = PollBatches(self._publisher, archiver, deadline.expires_at, progress=progress,
                              make_outcome=lambda count: PollResult(poll_id, HealthStatus.DEGRADED, len(names), outcomes.failed, count, None, batches.counts.snapshot()))

        def save_report() -> None:
            """Persist safe per-target attempt history or stop on a diagnostic storage failure."""

            nonlocal report_available
            if not report_available:
                return
            try:
                _write_jsonl(report_path, report.values())
            except OSError:
                report_available = False
                raise BrowserError("TikTok could not persist target progress", code="PROGRESS_REPORT_FAILED") from None

        def remember(event: RawPostEvent, target_deadline: float | None = None) -> None:
            """Deduplicate observations, stream bounded batches, and retain optional diagnostics."""

            if target_deadline is not None:
                batches.target_deadline = target_deadline
            events.setdefault(event["external_id"], event if output_root is not None else None)
            batches.add(event)

        def collect(page: Page) -> None:
            """Collect every selected target on the runtime-owned page."""

            nonlocal failed, completed, fatal
            controller = BrowsingController(page, self._browser_runtime, settings, deadline,
                                            self._logger, self._sampler, self._sleep)
            recovery_used = False
            consecutive: list[str] = []
            unproven: set[str] = set()
            # Attempts in a row that met a 429, whether or not their target completed.
            limited_in_a_row = 0

            def is_suspicious(name: str, error: BrowserError, item_count: int) -> bool | None:
                """Judge whether a failed target may mean that TikTok blocks this session.

                Returns:
                    True for a possible block, False when the target answered, and None when the profile itself
                    is broken (gone, private, renamed, or failing while others work), which proves neither.
                """

                if item_count or error.code in {"HTTP_404", "HTTP_410"}:
                    return False
                if error.code == "CONTENT_UNAVAILABLE":
                    return None
                if error.code == "TARGET_UNAVAILABLE" and name not in keywords:
                    unproven.add(name)
                    if name in self._broken_profiles:
                        return None
                return True

            def rest_after_limit(error: RateLimitedError) -> None:
                """Rest after a rate limit, always for the same time, then replace the page.

                Raises:
                    RateLimitedError: The pause budget is used up, or the pause does not fit the poll deadline.
                """

                nonlocal rate_limit_pauses
                if rate_limit_pauses >= settings.rate_limit_max_pauses:
                    raise error
                delay = error.retry_after_seconds
                if delay is None:
                    step = settings.rate_limit_pause_seconds
                    delay = sample_between(step * 0.9, step * 1.1, self._sampler)
                if delay >= deadline.remaining():
                    raise error
                rate_limit_pauses += 1
                controller.pause(delay, "RATE_LIMITED")
                controller.fresh_page(recovery=True)

            def slow_down(error: RateLimitedError) -> None:
                """Pause briefly after one 429 on a completed target, or rest when the target before met one too.

                The slowdown counts as a rate-limit pause in the poll result, so the server also lengthens the
                delay of the next batch, but it uses up no full rest. One that no longer fits the poll is skipped.

                Raises:
                    RateLimitedError: The wait the server asked for does not fit the poll deadline.
                """

                nonlocal rate_limit_slowdowns
                if limited_in_a_row >= 2:
                    rest_after_limit(error)
                    return
                step = settings.rate_limit_pause_seconds * RATE_LIMIT_SLOWDOWN_SHARE
                delay = max(sample_between(step * 0.9, step * 1.1, self._sampler), error.retry_after_seconds or 0)
                rate_limit_slowdowns += 1
                if delay < deadline.remaining():
                    controller.pause(delay, "RATE_LIMIT_SLOWDOWN")
                elif error.retry_after_seconds:
                    raise error

            def attempt(name: str, *, retry: bool = False) -> tuple[bool, bool | None]:
                """Run one target, preserving partial items; return its success and `is_suspicious`.

                A rate limit pauses the poll and retries the target once. Only an exhausted
                pause budget, or a pause that does not fit the poll deadline, stops the poll. A 429 that left
                the target complete only slows the poll down, unless the attempt before met one too.
                """

                nonlocal completed, limited_in_a_row
                if not retry:
                    controller.before_target()
                seen: dict[str, RawPostEvent] = {}

                def observe(event: RawPostEvent, target_deadline: float | None = None) -> None:
                    """Remember one target's observed identity without changing poll deduplication."""

                    seen.setdefault(event["external_id"], event)
                    remember(event, target_deadline)

                while True:
                    seen = {}
                    entry = report[name]
                    if len(entry["attempts"]) >= 2:
                        raise SearchResultsUnverifiedError("TikTok target retry budget was exhausted")
                    entry["state"] = "RUNNING"
                    entry["attempts"].append({"started_at": utc_now(), "error_code": None, "item_count": 0})
                    save_report()
                    error: BrowserError | None = None
                    absorbed: list[RateLimitedError] = []
                    try:
                        if name in keywords:
                            found = collect_keyword(controller.page, keywords[name], settings, poll_deadline=deadline,
                                                    sampler=self._sampler, on_event=observe, on_batch=batches.flush,
                                                    transcripts=transcripts, poll_id=poll_id, on_rate_limit=absorbed.append)
                        else:
                            window = self._ledger.max_age_hours(name, settings.max_age_hours)
                            if window != settings.max_age_hours:
                                self._logger.info("target_window", extra={"source": Source.TIKTOK, "poll_id": poll_id,
                                                                          "target_id": name, "window_hours": window})
                            found = collect_profile(controller.page, name, replace(settings, max_age_hours=window),
                                                    poll_deadline=deadline, sampler=self._sampler, on_event=observe,
                                                    on_batch=batches.flush, transcripts=transcripts, poll_id=poll_id,
                                                    on_rate_limit=absorbed.append)
                        for event in found:
                            validate_raw_post(event)
                            observe(event)
                        deadline.remaining()
                    except BrowserError as failure:
                        error = failure
                        for event in failure.events:
                            validate_raw_post(event)
                            observe(event)
                    except PollExecutionError as failure:
                        entry["state"] = "PARTIAL" if seen else "FAILED"
                        entry["attempts"][-1].update(finished_at=utc_now(), error_code=failure.code, item_count=len(seen))
                        outcomes.fail(name, failure.code, seen.values())
                        save_report()
                        raise
                    entry["attempts"][-1].update(finished_at=utc_now(), error_code=error.code if error else None,
                                                   item_count=len(seen))
                    # collector._collect raises TargetUnavailableError when TikTok exposes no parseable data;
                    # an empty return with error=None means valid videos were observed and all were older than cutoff.
                    entry["state"] = "COMPLETE" if error is None else "PARTIAL" if seen else (
                        "EMPTY_UNVERIFIED" if error.code == "EMPTY_RESULTS_OBSERVED" else "FAILED")
                    save_report()
                    limited_in_a_row = limited_in_a_row + 1 if absorbed or isinstance(error, RateLimitedError) else 0
                    if error is None:
                        completed += 1
                        outcomes.complete(name, seen.values())
                        if name not in keywords:
                            unproven.discard(name)
                            self._broken_profiles.discard(name)
                            self._broken_profiles.update(unproven)
                            unproven.clear()
                        log_event(self._logger, logging.INFO, "target_completed", source=Source.TIKTOK,
                                  poll_id=poll_id, target_id=name, item_count=len(seen))
                        if absorbed:
                            slow_down(absorbed[-1])
                        return True, False
                    outcomes.fail(name, error.code, seen.values())
                    log_event(self._logger, logging.WARNING, "target_failed", source=Source.TIKTOK,
                              poll_id=poll_id, target_id=name, error_code=error.code, item_count=len(seen))
                    if isinstance(error, RateLimitedError):
                        rest_after_limit(error)
                        if len(entry["attempts"]) >= 2:
                            # The target was already retried: it fails alone and the poll moves on.
                            return False, False
                        continue
                    if not isinstance(error, TargetUnavailableError) and not (
                        isinstance(error, CrawlTimeoutError) and error.code == "TARGET_TIMEOUT"
                    ):
                        raise error
                    return False, is_suspicious(name, error, len(seen))

            search_blocked = False

            def block_search() -> None:
                """Stop searching for the rest of the poll after recovery failed; profiles keep running.

                A blocked search used to end the whole poll (SEARCH_RESULTS_UNVERIFIED) even when every profile
                had been collected; with profiles in the poll the remaining keywords now fail on their own. A
                keyword-only poll still ends with SEARCH_RESULTS_UNVERIFIED.
                """

                nonlocal search_blocked
                if all(name in keywords for name in names):
                    # Nothing but searches left to run: the poll itself is unverified.
                    raise SearchResultsUnverifiedError("TikTok search could not be verified after recovery")
                search_blocked = True
                log_event(self._logger, logging.WARNING, "search_blocked", source=Source.TIKTOK, poll_id=poll_id,
                          error_code="SEARCH_RESULTS_UNVERIFIED")

            try:
                save_report()
                for name in names:
                    if search_blocked and name in keywords:
                        report[name]["state"] = "FAILED"
                        report[name]["attempts"].append({"started_at": utc_now(), "finished_at": utc_now(),
                                                         "error_code": "SEARCH_RESULTS_UNVERIFIED", "item_count": 0})
                        outcomes.fail(name, "SEARCH_RESULTS_UNVERIFIED")
                        save_report()
                        log_event(self._logger, logging.WARNING, "target_failed", source=Source.TIKTOK, poll_id=poll_id,
                                  target_id=name, error_code="SEARCH_RESULTS_UNVERIFIED", item_count=0)
                        continue
                    _, suspicious = attempt(name)
                    if suspicious:
                        consecutive.append(name)
                    elif suspicious is False:
                        consecutive.clear()
                    if len(consecutive) >= settings.empty_target_threshold:
                        if recovery_used:
                            block_search()
                            consecutive.clear()
                            continue
                        recovery_used = True
                        controller.pause(sample_between(settings.recovery_pause_min_seconds,
                                         settings.recovery_pause_max_seconds, self._sampler), "SEARCH_RESULTS_UNVERIFIED")
                        controller.fresh_page(recovery=True)
                        suspects, consecutive = consecutive, []
                        for index, suspect in enumerate(suspects):
                            success, suspicious = attempt(suspect, retry=True)
                            if index == 0 and not success:
                                block_search()
                                consecutive.clear()
                                break
                            if suspicious:
                                consecutive.append(suspect)
                            elif suspicious is False:
                                consecutive.clear()
                deadline.remaining()
            except PollCancelled:
                # Cancellation does not turn untouched targets into source failures.
                cancel_failed = sum(entry["state"] in {"FAILED", "EMPTY_UNVERIFIED", "PARTIAL"} for entry in report.values())
                batches.make_outcome = lambda count: PollResult(poll_id, HealthStatus.DEGRADED, len(names), cancel_failed, count, None, batches.counts.snapshot())
                batches.flush()
                raise
            except BrowserError as error:
                fatal = error
                log_event(
                    self._logger, logging.ERROR, "collection_failed", source=Source.TIKTOK,
                    poll_id=poll_id, error_code=error.code,
                )
            finally:
                failed = outcomes.failed
                save_report()

        try:
            with failure_scope("tiktok", "collection", poll_id=poll_id):
                self._browser_runtime.run(deadline, collect)
        except BrowserError as error:
            log_failure(error, source="tiktok", stage="collection", poll_id=poll_id)
            fatal = error
            failed = outcomes.failed
            log_event(
                self._logger, logging.ERROR, "collection_failed", source=Source.TIKTOK,
                poll_id=poll_id, error_code=error.code,
            )

        batches.flush()
        health_status = HealthStatus.DOWN if completed == 0 and not events else (
            HealthStatus.DEGRADED if failed or fatal is not None or batches.degraded else HealthStatus.HEALTHY
        )
        observed_at = utc_now()
        health = SourceHealthEvent(
            schema_version=SOURCE_HEALTH_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.TIKTOK,
            observed_at=observed_at, status=health_status,
        )
        if health_status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)
        records = [event for event in events.values() if event is not None]
        output_dir = output_root / poll_id if output_root is not None else None
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-tiktok.jsonl", records)
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        result = batches.finish(health,
                                lambda count: PollResult(poll_id, health_status, len(names), failed, count, output_dir, batches.counts.snapshot(),
                                                         outcomes.snapshot(), rate_limit_pauses + rate_limit_slowdowns))
        acknowledged = result.items_published
        # Recorded only after delivery: a profile whose videos failed to publish keeps its full window.
        self._ledger.record([name for name, entry in report.items() if entry["state"] == "COMPLETE" and name not in keywords],
                            started_at)
        log_event(
            self._logger, logging.INFO if health_status is HealthStatus.HEALTHY else logging.WARNING,
            "poll_completed", source=Source.TIKTOK, poll_id=poll_id,
            item_count=acknowledged, error_code=fatal.code if fatal else None,
        )
        if fatal is not None:
            fatal.outcome = result
            raise fatal
        return result
