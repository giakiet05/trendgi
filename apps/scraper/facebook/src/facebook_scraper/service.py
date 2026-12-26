"""Orchestrate one logged-out Facebook poll and publish its observed outcome."""

from __future__ import annotations

import json
import logging
from collections import Counter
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
    refresh_post,
)
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    AuthRequiredError,
    BrowserError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.pacing import Pace, SearchBreaker
from facebook_scraper.parser import utc_now
from facebook_scraper.refresh import RefreshLedger
from facebook_scraper.timeouts import Deadline

# This many refusals of one kind in a row mean Facebook gates the IP, not that each of those targets is private
# or broken.
REFUSAL_LIMITS = {"LOGIN_REQUIRED": 3, "PAGE_NOT_SERVED": 2}
# Seconds to wait after an unserved page before the next target shows whether the IP is blocked.
UNSERVED_PAUSE_SECONDS = (45.0, 75.0)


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
        refresh: RefreshLedger | None = None,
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
        @param refresh: Recent posts to open once more for their counters (logged out only). None never does.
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
        self._refresh = refresh or RefreshLedger(None, 0, 0)
        self._pace = Pace()
        self._searches = SearchBreaker()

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

        The shorter window saves scrolling through posts already published. Logged out the wall ends every
        visit after a few posts anyway, so all of them are kept: they cost nothing, they update counters, and
        a post older than a day shows that the visit saw the whole last day (``posts_per_day``).

        @param settings: Poll settings.
        @param name: Seed target.
        @param poll_id: Poll identity for the log line.
        @returns: Settings whose ``max_age_hours`` is the ledger window.
        """

        if settings.auth_mode == "logged_out":
            return settings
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

        Seeds run before keywords. A target that is unavailable or times out fails alone, and a refused
        search fails only the keywords. Throttling, a checkpoint, repeated login redirects or a browser
        failure stops the poll and is re-raised after health is published. Logged out, a poll that got
        through its targets ends by opening a few fast-growing posts again (``RefreshLedger``).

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
        refreshing = self._refresh.enabled and settings.auth_mode == "logged_out"
        observed: list[RawPostEvent] = []
        batches = PollBatches(self._publisher, archiver, deadline.expires_at, progress=progress,
                              make_outcome=lambda count: PollResult(poll_id, HealthStatus.DEGRADED, len(names), outcomes.failed, count, None, batches.counts.snapshot()))

        def remember(event: RawPostEvent, target_deadline: float | None = None) -> None:
            """Deduplicate across targets, stream bounded batches and keep optional diagnostics."""

            if event["external_id"] in events:
                return
            if target_deadline is not None:
                batches.target_deadline = target_deadline
            events[event["external_id"]] = event if output_root is not None else None
            if refreshing:
                observed.append(event)
            batches.add(event)

        def fail_target(name: str, code: str, found: Iterable[RawPostEvent] = ()) -> None:
            """Record and log one target that failed alone, with its partial events."""

            nonlocal failed
            found = list(found)
            outcomes.fail(name, code, found)
            failed += 1
            log_event(self._logger, logging.WARNING, "target_failed", source=Source.FACEBOOK, poll_id=poll_id,
                      target_id=name, error_code=code, item_count=len(found))

        def pause_between(page: Page, minimum: float, maximum: float) -> None:
            """Wait a sampled delay, longer while the pace recovers from a throttle."""

            seconds = self._sampler(minimum, maximum) * self._pace.factor
            if seconds > 0:
                controlled_sleep(deadline.timeout(seconds), lambda duration: page.wait_for_timeout(duration * 1000))

        refusals: Counter[str] = Counter()

        def blocked_by(code: str) -> bool:
            """Count refusals in a row; tell whether this one shows that Facebook blocks the IP."""

            if code not in REFUSAL_LIMITS:
                refusals.clear()
                return False
            refusals[code] += 1
            return refusals[code] >= REFUSAL_LIMITS[code]

        def pause_before_page(page: Page, minimum: float, maximum: float) -> None:
            """Wait the usual delay, or longer when the page before was not served."""

            pause_between(page, *(UNSERVED_PAUSE_SECONDS if refusals["PAGE_NOT_SERVED"] else (minimum, maximum)))

        def reopen(page: Page) -> None:
            """Observe the counters of the ledger's due posts again; an unreadable post is skipped."""

            now = datetime.now(timezone.utc)
            for post in self._refresh.due(now, exclude=events):
                try:
                    pause_before_page(page, settings.target_delay_min_seconds, settings.target_delay_max_seconds)
                    self._refresh.opened(post, now)
                    remember(refresh_post(page, post, settings, poll_deadline=deadline, sampler=self._sampler), deadline.expires_at)
                except CrawlTimeoutError as error:
                    log_event(self._logger, logging.WARNING, "refresh_stopped", source=Source.FACEBOOK, poll_id=poll_id, error_code=error.code)
                    return
                except (TargetUnavailableError, ValueError) as error:
                    log_event(self._logger, logging.WARNING, "refresh_failed", source=Source.FACEBOOK, poll_id=poll_id,
                              target_id=post.seed, error_code=getattr(error, "code", "INVALID_POST_DATA"))
                    if blocked_by(getattr(error, "code", "INVALID_POST_DATA")):
                        raise RateLimitedError("Facebook refuses every page", code="FACEBOOK_THROTTLED") from error
                else:
                    refusals.clear()
                    log_event(self._logger, logging.INFO, "refresh_completed", source=Source.FACEBOOK, poll_id=poll_id, target_id=post.seed, item_count=1)

        def collect(page: Page) -> None:
            """Collect every selected target on the runtime-owned page."""

            nonlocal completed
            if settings.auth_mode == "session" and not has_session(page):
                # Session mode never falls back to logged-out collection and never signs in again by itself.
                raise AuthRequiredError("The Facebook profile holds no signed-in session; run --login", code="SESSION_MISSING")
            if settings.block_media and archiver is None:
                # Decoded images dominate Chrome's memory and nothing reads them when archiving is off.
                block_media(page)
            for index, name in enumerate(names):
                deadline.remaining()
                if name in keywords and self._searches.is_open:
                    fail_target(name, "SEARCH_BLOCKED")
                    continue
                if index:
                    if settings.batch_cooldown_every > 0 and index % settings.batch_cooldown_every == 0:
                        pause = self._sampler(settings.batch_cooldown_min_seconds, settings.batch_cooldown_max_seconds)
                        if pause > 0:
                            log_event(self._logger, logging.INFO, "batch_cooldown", source=Source.FACEBOOK, poll_id=poll_id)
                            controlled_sleep(deadline.timeout(pause), lambda seconds: page.wait_for_timeout(seconds * 1000))
                    elif name in keywords or names[index - 1] in keywords:
                        pause_before_page(page, settings.keyword_delay_min_seconds, settings.keyword_delay_max_seconds)
                    else:
                        pause_before_page(page, settings.target_delay_min_seconds, settings.target_delay_max_seconds)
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
                    if blocked_by(error.code):
                        outcomes.fail(name, "FACEBOOK_THROTTLED", error.events)
                        raise RateLimitedError("Facebook refuses every target", code="FACEBOOK_THROTTLED") from error
                    if error.code == "POLL_TIMEOUT":
                        outcomes.fail(name, error.code, error.events)
                        raise
                    fail_target(name, error.code, error.events)
                    continue
                except BrowserError as error:
                    for event in error.events:
                        remember(event)
                    if error.code != "SEARCH_BLOCKED":
                        outcomes.fail(name, error.code, error.events)
                        raise
                    # DuckDuckGo's refusal says nothing about Facebook: seeds go on, searches pause.
                    self._searches.blocked()
                    fail_target(name, error.code, error.events)
                    continue
                if found or name not in keywords:
                    # A search without results opened no Facebook page, so it proves nothing.
                    refusals.clear()
                if name in keywords:
                    self._searches.succeeded()
                completed += 1
                completed_names.append(name)
                outcomes.complete(name, found)
                log_event(self._logger, logging.INFO, "target_completed", source=Source.FACEBOOK, poll_id=poll_id,
                          target_id=name, item_count=len(found))
            if refreshing:
                reopen(page)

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

        if isinstance(fatal, RateLimitedError):
            self._pace.throttled()
        elif fatal is None:
            self._pace.clean()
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
        if refreshing:
            self._refresh.record(observed, datetime.now(timezone.utc))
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
