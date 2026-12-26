"""Orchestrate one logged-out Facebook poll and publish its observed outcome."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol
from uuid import uuid7

from patchright.sync_api import Page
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
from scraper_shared.validation import validate_source_health
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION,
    HealthStatus,
    RawPostEvent,
    Source,
    SourceHealthEvent,
)

from facebook_scraper.browser import (
    BrowserRuntime,
    PersistentBrowserRuntime,
    block_media,
    has_session,
    wait_for_session,
)
from facebook_scraper.collector import (
    DelaySampler,
    collect_keyword,
    collect_page,
    random_between,
)
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    AuthRequiredError,
    BrowserError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from facebook_scraper.parser import utc_now
from facebook_scraper.timeouts import Deadline


class EventPublisher(Protocol):
    """Describe acknowledged Kafka writes required by the Facebook service."""

    def publish_raw_posts(self, events: Iterable[RawPostEvent]) -> int:
        """Publish raw observations or raise a delivery failure."""

    def publish_source_health(self, event: SourceHealthEvent) -> None:
        """Publish the observed health outcome or raise a delivery failure."""


@dataclass(frozen=True, slots=True)
class PollResult:
    """Return poll identity, source health, acknowledged item count and target counts."""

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


def media_failed(batches: PollBatches) -> bool:
    """Tell whether image archiving failed, ignoring albums Facebook itself truncated.

    The shared rule also degrades a poll for every item whose media is not COMPLETE. On Facebook a
    PARTIAL item is an album the feed renders only partly ("+N"); the stored data says PARTIAL, but it
    is how the source shows the post, not a collection failure, so it does not degrade health.

    @param batches: Poll batch accumulator.
    @returns: True when archiving was on and at least one image failed.
    """

    return batches.archiver is not None and bool(batches.counts.media_failed)


class FacebookScraperService:
    """Run seed Page and keyword collection through injectable browser and publisher boundaries."""

    def __init__(
        self, settings: ScraperSettings, seeds: dict[str, str], publisher: EventPublisher,
        logger: logging.Logger, *,
        browser_runtime: BrowserRuntime | None = None,
        sampler: DelaySampler = random_between,
        keywords: dict[str, str] | None = None,
        archiver: MediaArchiver | None = None,
        ledger: TargetLedger | None = None,
    ) -> None:
        """Bind runtime dependencies; the browser lives for the whole service.

        @param settings: Startup settings (per-command overrides are applied per poll).
        @param seeds: CLI seed Pages (empty for the API, which receives targets per command).
        @param publisher: Kafka publisher.
        @param logger: Structured logger.
        @param browser_runtime: Injectable runtime; defaults to a persistent Chrome profile.
        @param sampler: Injectable jitter source.
        @param keywords: CLI keyword targets.
        @param archiver: Optional image archiver (Facebook events carry no media yet).
        @param ledger: Last completed poll per Page or Group; known ones only re-read recent posts. None
            reads the full ``max_age_hours`` window every time.
        """

        self._settings = settings
        self._seeds = seeds
        self._keywords = keywords or {}
        self._publisher = publisher
        self._logger = logger
        self._runtime = browser_runtime or PersistentBrowserRuntime(settings, logger)
        self._sampler = sampler
        self._archiver = archiver
        self._ledger = ledger or TargetLedger(None)

    @property
    def target_names(self) -> set[str]:
        """Expose local Page and keyword IDs for standalone CLI selection."""

        return self._seeds.keys() | self._keywords.keys()

    def start(self) -> None:
        """Start and retain the browser runtime for the service lifetime."""

        self._runtime.start()

    def close(self) -> None:
        """Close the browser runtime during service shutdown."""

        self._runtime.close()

    def session_signed_in(self) -> bool:
        """Report whether the persistent profile holds a signed-in Facebook session.

        Runs on the browser thread, so it waits for a poll in progress to finish.

        @returns: True when the ``c_user`` cookie is present.
        @raises BrowserError: When Chrome cannot be reached.
        """

        return self._runtime.run(Deadline.after(self._settings.browser_timeout_seconds), has_session)

    def open_login(self) -> bool:
        """Show Facebook's login page in the service's own Chrome window and wait for an operator.

        The window is the one on the virtual display, reachable through the noVNC viewer
        (``FACEBOOK_REMOTE_DISPLAY``); on a headless server this is the only way to sign in, because the
        CLI ``--login`` cannot open the profile while the service holds it. Polls queue behind the wait.

        @returns: True when a signed-in session was observed before ``login_timeout_seconds``.
        @raises BrowserError: When Chrome cannot be reached.
        """

        budget = Deadline.after(self._settings.login_timeout_seconds)
        signed_in = self._runtime.run(budget, lambda page: wait_for_session(
            page, budget, self._logger, navigation_seconds=self._settings.browser_timeout_seconds))
        log_event(self._logger, logging.INFO if signed_in else logging.WARNING, "login_finished", source=Source.FACEBOOK,
                  error_code=None if signed_in else "SESSION_NOT_ESTABLISHED")
        return signed_in

    def _page_settings(self, settings: ScraperSettings, name: str, poll_id: str) -> ScraperSettings:
        """Return the settings of one Page or Group with the age window its ledger entry allows.

        @param settings: Poll settings.
        @param name: Seed target.
        @param poll_id: Poll identity for the log line.
        @returns: Settings whose ``max_age_hours`` is the ledger window.
        """

        window = self._ledger.max_age_hours(name, settings.max_age_hours)
        if window == settings.max_age_hours:
            return settings
        self._logger.info("target_window", extra={"source": Source.FACEBOOK, "poll_id": poll_id, "target_id": name,
                                                  "window_hours": window})
        return replace(settings, max_age_hours=window)

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Validate backend targets and freeze effective defaults before queueing.

        @param command: Backend command.
        @returns: Normalized command.
        @raises ValueError: On invalid targets or options.
        """

        prepared = prepare_command(command, Source.FACEBOOK, self._settings)
        validate_image_storage(prepared, self._archiver)
        return prepared

    def run_poll(
        self, selected_targets: list[str] | None = None, output_root: Path | None = None,
        *, poll_id: str | None = None, command: PollCommand | None = None,
        progress: Callable[[dict[str, int]], None] | None = None,
    ) -> PollResult:
        """Collect the selected targets, publish events and health, and return counters.

        Seeds run before keywords. A target that is unavailable or times out fails alone; throttling,
        a login redirect or a browser failure stops the poll and is re-raised after health is published.

        @param selected_targets: Target IDs (Page names or ``keyword:<query>``); None selects all.
        @param output_root: Optional directory for diagnostic JSONL mirrors.
        @param poll_id: Identity assigned by the API worker; generated for the CLI.
        @param command: Backend command carrying targets and overrides.
        @param progress: Live progress callback.
        @returns: The poll result.
        @raises ValueError: On unknown or empty targets.
        @raises BrowserError: On a poll-stopping failure, with ``outcome`` attached.
        """

        settings, seeds, keywords = self._settings, self._seeds, self._keywords
        if command is not None:
            command = self.prepare_command(command)
            settings = command_settings(settings, command, Source.FACEBOOK)
            seeds, keywords = profile_targets(command)
        names = list(dict.fromkeys(selected_targets if selected_targets is not None else [*seeds, *keywords]))
        if not names or set(names) - (seeds.keys() | keywords.keys()):
            raise ValueError("Facebook poll requires known nonempty targets")
        names = _order_targets(names, keywords, interleave=settings.interleave_keywords)
        poll_id = poll_id or str(uuid7())
        if Path(poll_id).name != poll_id or poll_id in {".", ".."}:
            raise ValueError("Facebook poll identity must be a safe path component")
        deadline = Deadline.after(settings.poll_timeout_seconds)
        started_at = datetime.now(timezone.utc)
        completed_names: list[str] = []
        log_event(self._logger, logging.INFO, "poll_started", source=Source.FACEBOOK, poll_id=poll_id)
        events: dict[str, RawPostEvent | None] = {}
        failed = 0
        completed = 0
        outcomes = TargetOutcomes(names, keywords, settings.seed_limit, always_cut=settings.auth_mode == "logged_out")
        fatal: BrowserError | None = None
        archiver = self._archiver if command is None or settings.download_images else None
        batches = PollBatches(self._publisher, archiver, deadline.expires_at, progress=progress,
                              make_outcome=lambda count: PollResult(poll_id, HealthStatus.DEGRADED, len(names), outcomes.failed, count, None, batches.counts.snapshot()))

        def remember(event: RawPostEvent, target_deadline: float | None = None) -> None:
            """Deduplicate across targets, stream bounded batches and keep optional diagnostics."""

            if event["external_id"] in events:
                return
            if target_deadline is not None:
                batches.target_deadline = target_deadline
            events[event["external_id"]] = event if output_root is not None else None
            batches.add(event)

        def collect(page: Page) -> None:
            """Collect every selected target on the runtime-owned page."""

            nonlocal failed, completed
            if settings.auth_mode == "session" and not has_session(page):
                # Session mode never falls back to logged-out collection and never signs in again by itself.
                raise AuthRequiredError("The Facebook profile holds no signed-in session; run --login", code="SESSION_MISSING")
            if settings.block_media and archiver is None:
                # Decoded images dominate Chrome's memory and nothing reads them when archiving is off.
                block_media(page)
            for index, name in enumerate(names):
                deadline.remaining()
                if index:
                    if settings.batch_cooldown_every > 0 and index % settings.batch_cooldown_every == 0:
                        pause = self._sampler(settings.batch_cooldown_min_seconds, settings.batch_cooldown_max_seconds)
                        if pause > 0:
                            log_event(self._logger, logging.INFO, "batch_cooldown", source=Source.FACEBOOK, poll_id=poll_id)
                            controlled_sleep(deadline.timeout(pause), lambda seconds: page.wait_for_timeout(seconds * 1000))
                    elif name in keywords or names[index - 1] in keywords:
                        pause = self._sampler(settings.keyword_delay_min_seconds, settings.keyword_delay_max_seconds)
                        if pause > 0:
                            controlled_sleep(deadline.timeout(pause), lambda seconds: page.wait_for_timeout(seconds * 1000))
                    else:
                        pause = self._sampler(settings.target_delay_min_seconds, settings.target_delay_max_seconds)
                        if pause > 0:
                            controlled_sleep(deadline.timeout(pause), lambda seconds: page.wait_for_timeout(seconds * 1000))
                    deadline.remaining()
                try:
                    with failure_scope("facebook", "collection", poll_id=poll_id, target_id=name):
                        found = (collect_keyword(page, keywords[name], settings, poll_deadline=deadline, sampler=self._sampler,
                                                 on_event=remember, on_batch=batches.flush, poll_id=poll_id)
                                 if name in keywords else
                                 collect_page(page, name, self._page_settings(settings, name, poll_id), poll_deadline=deadline,
                                              sampler=self._sampler, on_event=remember, on_batch=batches.flush, poll_id=poll_id))
                except (TargetUnavailableError, CrawlTimeoutError) as error:
                    for event in error.events:
                        remember(event)
                    outcomes.fail(name, error.code, error.events)
                    if error.code == "POLL_TIMEOUT":
                        raise
                    failed += 1
                    log_event(self._logger, logging.WARNING, "target_failed", source=Source.FACEBOOK, poll_id=poll_id,
                              target_id=name, error_code=error.code, item_count=len(error.events))
                    continue
                except BrowserError as error:
                    for event in error.events:
                        remember(event)
                    outcomes.fail(name, error.code, error.events)
                    raise
                completed += 1
                completed_names.append(name)
                outcomes.complete(name, found)
                log_event(self._logger, logging.INFO, "target_completed", source=Source.FACEBOOK, poll_id=poll_id,
                          target_id=name, item_count=len(found))

        try:
            with failure_scope("facebook", "collection", poll_id=poll_id):
                self._runtime.run(deadline, collect)
        except PollCancelled:
            batches.flush()
            raise
        except BrowserError as error:
            log_failure(error, source="facebook", stage="collection", poll_id=poll_id)
            fatal = error
            failed = outcomes.failed
            log_event(self._logger, logging.ERROR, "poll_stopped", source=Source.FACEBOOK, poll_id=poll_id, error_code=error.code)

        batches.flush()
        health_status = HealthStatus.DOWN if completed == 0 and not events else (
            HealthStatus.DEGRADED if failed or fatal is not None or media_failed(batches) else HealthStatus.HEALTHY)
        observed_at = utc_now()
        health = SourceHealthEvent(schema_version=SOURCE_HEALTH_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.FACEBOOK,
                                   observed_at=observed_at, status=health_status)
        if health_status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)
        output_dir = output_root / poll_id if output_root is not None else None
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-facebook.jsonl", [event for event in events.values() if event is not None])
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        result = batches.finish(health, lambda count: PollResult(poll_id, health_status, len(names), failed, count, output_dir, batches.counts.snapshot(), outcomes.snapshot()))
        # Recorded only after delivery: a Page whose posts failed to publish keeps its full window.
        self._ledger.record([name for name in completed_names if name not in keywords], started_at)
        log_event(self._logger, logging.INFO if health_status is HealthStatus.HEALTHY else logging.WARNING,
                  "poll_completed", source=Source.FACEBOOK, poll_id=poll_id, item_count=result.items_published,
                  error_code=fatal.code if fatal else None)
        if fatal is not None:
            fatal.outcome = result
            raise fatal
        return result


def _order_targets(names: list[str], keywords: dict[str, str], *, interleave: bool) -> list[str]:
    """Order targets so seeds lead and multiple keywords are spread across seeds to avoid search bursts.

    @param names: Deduplicated target IDs to execute.
    @param keywords: Mapping of keyword target IDs to queries.
    @param interleave: When True and there are enough seeds/keywords, spread keywords evenly between seeds.
    @returns: Ordered target list.
    """

    seed_names = [name for name in names if name not in keywords]
    keyword_names = [name for name in names if name in keywords]
    if not interleave or len(keyword_names) < 2 or len(seed_names) < 4:
        return [*seed_names, *keyword_names]
    step = max(1, len(seed_names) // len(keyword_names))
    ordered: list[str] = []
    kw_index = 0
    for idx, seed in enumerate(seed_names, start=1):
        ordered.append(seed)
        if idx % step == 0 and kw_index < len(keyword_names):
            ordered.append(keyword_names[kw_index])
            kw_index += 1
    ordered.extend(keyword_names[kw_index:])
    return ordered
