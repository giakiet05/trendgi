"""Orchestrate one public TikTok poll and publish its observed outcome."""

from __future__ import annotations

import json
import logging
import time
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Protocol
from uuid import uuid7

from playwright.sync_api import Page
from trend_contracts import (
    SOURCE_HEALTH_SCHEMA_VERSION, HealthStatus, RawPostEvent, Source, SourceHealthEvent,
)

from scraper_shared.logging import log_event
from scraper_shared.validation import validate_raw_post, validate_source_health
from tiktok_scraper.browser import open_browser
from tiktok_scraper.collector import collect_keyword, collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import BrowserError, CrawlTimeoutError, TargetUnavailableError
from tiktok_scraper.parser import utc_now
from tiktok_scraper.pacing import DelaySampler, random_between, sample_between
from tiktok_scraper.timeouts import Deadline


class EventPublisher(Protocol):
    """Describe acknowledged Kafka writes required by the TikTok service."""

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
        browser_factory: Callable[[ScraperSettings, Deadline], AbstractContextManager[Page]] = open_browser,
        sleep: Callable[[float], None] = time.sleep,
        sampler: DelaySampler = random_between,
        keywords: dict[str, str] | None = None,
    ) -> None:
        """Bind runtime dependencies; browser lifetime remains inside each run_poll call."""

        self._settings = settings
        self._seeds = seeds
        self._keywords = keywords or {}
        self._publisher = publisher
        self._logger = logger
        self._browser_factory = browser_factory
        self._sleep = sleep
        self._sampler = sampler

    @property
    def target_names(self) -> set[str]:
        """Expose configured profile and keyword target IDs to the command API."""

        return self._seeds.keys() | self._keywords.keys()

    def run_poll(
        self, selected_targets: list[str] | None = None, output_root: Path | None = None,
        *, poll_id: str | None = None,
    ) -> PollResult:
        """Collect configured handles, publish health even on auth failures, and return counters."""

        names = list(dict.fromkeys(
            selected_targets if selected_targets is not None else [*self._seeds, *self._keywords],
        ))
        if not names or set(names) - self.target_names:
            raise ValueError("TikTok poll requires known nonempty targets")
        poll_id = poll_id or str(uuid7())
        deadline = Deadline.after(self._settings.poll_timeout_seconds)
        log_event(self._logger, logging.INFO, "poll_started", source=Source.TIKTOK, poll_id=poll_id)
        events: dict[str, RawPostEvent] = {}
        failed = 0
        completed = 0
        fatal: BrowserError | None = None
        try:
            with self._browser_factory(self._settings, deadline) as page:
                for index, name in enumerate(names):
                    deadline.remaining()
                    if index and self._settings.target_delay_max_seconds:
                        delay = sample_between(
                            self._settings.target_delay_min_seconds,
                            self._settings.target_delay_max_seconds,
                            self._sampler,
                        )
                        self._sleep(deadline.timeout(delay))
                        deadline.remaining()
                    try:
                        found = (
                            collect_keyword(
                                page, self._keywords[name], self._settings,
                                poll_deadline=deadline, sampler=self._sampler,
                            )
                            if name in self._keywords else collect_profile(
                                page, name, self._settings,
                                poll_deadline=deadline, sampler=self._sampler,
                            )
                        )
                        for event in found:
                            validate_raw_post(event)
                            events.setdefault(event["external_id"], event)
                        deadline.remaining()
                    except BrowserError as error:
                        for event in error.events:
                            validate_raw_post(event)
                            events.setdefault(event["external_id"], event)
                        if not isinstance(error, TargetUnavailableError) and not (
                            isinstance(error, CrawlTimeoutError) and error.code == "TARGET_TIMEOUT"
                        ):
                            raise
                        failed += 1
                        log_event(
                            self._logger, logging.WARNING, "target_failed", source=Source.TIKTOK,
                            poll_id=poll_id, target_id=name, error_code=error.code, item_count=len(error.events),
                        )
                    else:
                        completed += 1
                        log_event(
                            self._logger, logging.INFO, "target_completed", source=Source.TIKTOK,
                            poll_id=poll_id, target_id=name, item_count=len(found),
                        )
            deadline.remaining()
        except BrowserError as error:
            fatal = error
            failed = len(names) - completed
            log_event(
                self._logger, logging.ERROR, "browser_failed", source=Source.TIKTOK,
                poll_id=poll_id, error_code=error.code,
            )

        health_status = HealthStatus.DOWN if completed == 0 and not events else (
            HealthStatus.DEGRADED if failed or fatal is not None else HealthStatus.HEALTHY
        )
        observed_at = utc_now()
        health = SourceHealthEvent(
            schema_version=SOURCE_HEALTH_SCHEMA_VERSION, event_id=str(uuid7()), source=Source.TIKTOK,
            observed_at=observed_at, status=health_status,
        )
        if health_status is HealthStatus.HEALTHY:
            health["last_success_at"] = observed_at
        validate_source_health(health)
        records = list(events.values())
        output_dir = output_root / poll_id if output_root is not None else None
        if output_dir is not None:
            _write_jsonl(output_dir / "raw-tiktok.jsonl", records)
            _write_jsonl(output_dir / "source-health.jsonl", [health])
        acknowledged = self._publisher.publish_raw_posts(records)
        self._publisher.publish_source_health(health)
        log_event(
            self._logger, logging.INFO if health_status is HealthStatus.HEALTHY else logging.WARNING,
            "poll_completed", source=Source.TIKTOK, poll_id=poll_id,
            item_count=acknowledged, error_code=fatal.code if fatal else None,
        )
        if fatal is not None:
            raise fatal
        return PollResult(
            poll_id, health_status, len(names), failed, acknowledged, output_dir,
        )
