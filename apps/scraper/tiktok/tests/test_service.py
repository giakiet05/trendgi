"""Check Kafka orchestration, partial outcomes, and poll-local deduplication."""

import json
import logging
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.control import PollCancelled, PollControl, checkpoint
from scraper_shared.kafka import PublishError
from scraper_shared.outcomes import PollExecutionError
from test_parser_config import sample_item
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import (
    AccessDeniedError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.service import TikTokScraperService
from trend_contracts import HealthStatus

# Polls write progress reports under report_root and the browser keeps a profile in session_dir;
# both default to image-only paths (/app/tmp, /app/session), so tests use a temporary directory.
_scratch = TemporaryDirectory(prefix="tiktok-test-")


def tearDownModule() -> None:
    """Remove the reports and browser profile written by this module's tests."""

    _scratch.cleanup()


def make_settings(**overrides: object) -> ScraperSettings:
    """Build settings whose reports and browser profile live in a temporary directory."""

    root = Path(_scratch.name)
    return ScraperSettings(report_root=root / "reports", session_dir=root / "session", **overrides)


class FakePublisher:
    """Capture validated publication attempts and emulate confirmed delivery."""

    def __init__(self) -> None:
        """Start empty raw and health observation histories."""

        self.raw = []
        self.health = []

    def publish_raw_posts(self, events) -> int:
        """Retain raw events and return their acknowledged count."""

        records = list(events)
        self.raw.extend(records)
        return len(records)

    def publish_source_health(self, event) -> None:
        """Retain observed source status for assertions."""

        self.health.append(event)

    def is_ready(self, timeout=1) -> bool:
        """Report a healthy broker fixture without contacting Kafka."""

        return True


class FakePersistentRuntime:
    """Retain one page across independently invoked service polls."""

    def __init__(self) -> None:
        """Create one page and empty lifecycle counters."""

        self.page = MagicMock()
        self.started = 0
        self.closed = 0
        self.operations = 0

    def start(self) -> None:
        """Record service startup without replacing the retained page."""

        self.started += 1

    def run(self, budget, operation):
        """Execute each independent poll against the same retained page."""

        self.operations += 1
        return operation(self.page)

    def close(self) -> None:
        """Record the single explicit service shutdown."""

        self.closed += 1


@contextmanager
def fake_browser(settings, deadline):
    """Yield an injectable browser fixture without launching Chromium."""

    yield MagicMock()


class ServiceTests(unittest.TestCase):
    """Require real observation outcomes rather than treating normal returns as health."""

    def test_cancel_flush_failure_preserves_confirmed_count(self) -> None:
        """Unconfirmed cancellation flush fails the run rather than claiming clean cancellation."""
        control = PollControl()
        control.start()
        event = self.event
        self.publisher.publish_raw_posts = MagicMock(side_effect=PublishError("delivery failed", acknowledged_count=1))

        def collect(*args, **kwargs):
            """Retain one complete item then stop at the next cooperative boundary."""
            kwargs["on_event"](event)
            control.request("cancel",1)
            checkpoint()

        with control.bind(), patch("tiktok_scraper.service.collect_profile",side_effect=collect):
            with self.assertRaises(PollExecutionError) as caught:
                self.service.run_poll(["vtv24news"])
        self.assertEqual(caught.exception.code,"PUBLISH_FAILED")
        self.assertEqual(caught.exception.outcome.items_published,1)
        self.assertEqual(caught.exception.outcome.targets_failed,0)
        self.assertEqual(self.publisher.health,[])

    def test_cancel_flushes_completed_item_without_source_down(self) -> None:
        """Cancel inside a target, retaining its completed item and no fabricated health."""
        control = PollControl()
        control.start()
        event = self.event

        def collect(*args, **kwargs):
            """Stream one complete item before observing cancellation at the next boundary."""
            kwargs["on_event"](event)
            control.request("cancel", 1)
            checkpoint()

        with control.bind(), patch("tiktok_scraper.service.collect_profile", side_effect=collect):
            with self.assertRaises(PollCancelled):
                self.service.run_poll(["vtv24news"])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(self.publisher.health, [])

    def test_pause_resume_inside_target_does_not_repeat_collection(self) -> None:
        """Resume the same target stack with its item buffer and dedup state intact."""
        control = PollControl()
        control.start()
        event = self.event
        failures = []

        def resume() -> None:
            """Resume only after the collection owner has confirmed pause."""
            with control.condition:
                if not control.condition.wait_for(lambda: control.state == "PAUSED", timeout=2):
                    failures.append("pause was not acknowledged")
                    control.shutdown()
                    return
                control.request("resume", 2)

        def collect(*args, **kwargs):
            """Keep a completed item on the live collector stack across pause."""
            kwargs["on_event"](event)
            control.request("pause", 1)
            thread = threading.Thread(target=resume)
            thread.start()
            try:
                kwargs["poll_deadline"].remaining()
            finally:
                thread.join(2)
            return [event]

        with control.bind(), patch("tiktok_scraper.service.collect_profile", side_effect=collect), patch("tiktok_scraper.service.collect_keyword", return_value=[]):
            self.service.run_poll(["vtv24news"])
        self.assertEqual(failures, [])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(control.state, "RUNNING")

    def test_backend_command_reuses_browser_and_isolates_overrides(self) -> None:
        """Run new targets without seed files while retaining one persistent runtime."""

        runtime = FakePersistentRuntime()
        service = TikTokScraperService(make_settings(pacing_enabled=False, ), {}, self.publisher,
            logging.getLogger("test.tiktok.command"), browser_runtime=runtime, sleep=lambda _delay: None,
            sampler=lambda minimum, maximum: minimum)
        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": "@NewCreator", "display_name": "New"},
            {"kind": "KEYWORD", "query": " NEW TOPIC "},
        ], options={"seed_item_limit": 7, "keyword_item_limit": 9, "target_delay_min_seconds": 0, "target_delay_max_seconds": 0})
        service.start()
        try:
            with patch("tiktok_scraper.service.collect_profile", return_value=[]) as profile, patch("tiktok_scraper.service.collect_keyword", return_value=[]) as search:
                self.assertEqual(service.run_poll(command=command).targets_requested, 2)
                self.assertEqual(profile.call_args.args[1], "newcreator")
                self.assertEqual(profile.call_args.args[2].seed_limit, 7)
                self.assertEqual(search.call_args.args[1], "new topic")
                self.assertEqual(search.call_args.args[2].keyword_limit, 9)
                service.run_poll(command=PollCommand(command_id=str(uuid7()), targets=command.targets))
                self.assertEqual(profile.call_args.args[2].seed_limit, 100)
                self.assertEqual(profile.call_args.args[2].target_delay_min_seconds, 3)
                self.assertEqual(search.call_args.args[2].keyword_limit, 100)
            self.assertEqual((runtime.started, runtime.closed, runtime.operations), (1, 0, 2))
            self.assertEqual(service.target_names, set())
        finally:
            service.close()

    def setUp(self) -> None:
        """Bind exact targets with a fake browser and acknowledged publisher."""

        self.publisher = FakePublisher()
        settings = make_settings(pacing_enabled=False, target_delay_min_seconds=0, target_delay_max_seconds=0)
        self.service = TikTokScraperService(
            settings, {"vtv24news": "vtv24news"}, self.publisher,
            logging.getLogger("test.tiktok"), browser_factory=fake_browser,
            sampler=lambda minimum, maximum: minimum,
            keywords={"keyword:topic": "topic"},
        )
        self.event = video_event(sample_item(), "vtv24news", 1, utc_now())

    @patch("tiktok_scraper.service.collect_profile")
    def test_ledger_shortens_a_completed_profile_on_the_next_poll(self, profile: MagicMock) -> None:
        """A COMPLETE profile is recorded after delivery and then read with the short window."""

        from scraper_shared.ledger import TargetLedger

        profile.return_value = [self.event]
        with TemporaryDirectory() as directory:
            self.service._ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            self.service.run_poll(["vtv24news"])
            self.service.run_poll(["vtv24news"])
        self.assertEqual([call.args[2].max_age_hours for call in profile.call_args_list], [168, 24])

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_seed_search_dedup_is_local_and_mirrors_match_publications(self, profile: MagicMock, keyword: MagicMock) -> None:
        """Publish one video in a combined poll but retain a later metric observation."""

        profile.return_value = keyword.return_value = [self.event]
        with TemporaryDirectory() as directory:
            first = self.service.run_poll(output_root=Path(directory))
            mirrored = [json.loads(line) for line in (first.output_dir / "raw-tiktok.jsonl").read_text().splitlines()]
            self.assertEqual(mirrored, [self.event])
            self.assertEqual(first.items_published, 1)
            self.assertEqual(first.status, "HEALTHY")
            second = self.service.run_poll(["vtv24news"])
        self.assertNotEqual(first.poll_id, second.poll_id)
        self.assertEqual(len(self.publisher.raw), 2)
        self.assertEqual(len(self.publisher.health), 2)

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_separate_seed_and_keyword_polls_share_runtime_page(self, profile: MagicMock, keyword: MagicMock) -> None:
        """Keep poll IDs and publications separate while reusing one browser page."""

        runtime = FakePersistentRuntime()
        service = TikTokScraperService(
            make_settings(pacing_enabled=False, target_delay_min_seconds=0, target_delay_max_seconds=0),
            {"vtv24news": "vtv24news"}, self.publisher,
            logging.getLogger("test.tiktok.runtime"), browser_runtime=runtime,
            keywords={"keyword:topic": "topic"},
        )
        profile.return_value = keyword.return_value = [self.event]
        service.start()
        seed_result = service.run_poll(["vtv24news"])
        keyword_result = service.run_poll(["keyword:topic"])
        self.assertNotEqual(seed_result.poll_id, keyword_result.poll_id)
        self.assertIs(profile.call_args.args[0], runtime.page)
        self.assertIs(keyword.call_args.args[0], runtime.page)
        self.assertEqual((runtime.started, runtime.operations, runtime.closed), (1, 2, 0))
        service.close()
        self.assertEqual(runtime.closed, 1)

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_partial_operation_timeout_keeps_data_and_runs_next_target(self, profile: MagicMock, keyword: MagicMock) -> None:
        """A DOM timeout stays target-local and retains confirmed observations."""

        error = TargetUnavailableError("Browser operation timed out", code="BROWSER_OPERATION_TIMEOUT")
        error.events = [self.event]
        profile.side_effect = error
        keyword.return_value = [self.event]
        result = self.service.run_poll()
        self.assertEqual((result.status, result.targets_failed, result.items_published), ("DEGRADED", 1, 1))
        keyword.assert_called_once()

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_partial_target_timeout_keeps_data_and_runs_next_target(self, profile: MagicMock, keyword: MagicMock) -> None:
        """Mark partial collection DEGRADED without discarding observed records."""

        error = CrawlTimeoutError("TARGET_TIMEOUT")
        error.events = [self.event]
        profile.side_effect = error
        keyword.return_value = [self.event]
        result = self.service.run_poll()
        self.assertEqual((result.status, result.targets_failed, result.items_published), ("DEGRADED", 1, 1))
        keyword.assert_called_once()

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_challenge_and_global_timeout_stop_poll_but_publish_partial(self, profile: MagicMock, keyword: MagicMock) -> None:
        """Expose fatal access/budget codes only after preserving earlier observations."""

        for error in (ChallengeRequiredError("Manual verification required"), CrawlTimeoutError("POLL_TIMEOUT")):
            error.events = [self.event]
            profile.side_effect = error
            with self.assertRaises(type(error)):
                self.service.run_poll()
            keyword.assert_not_called()
            self.assertEqual(self.publisher.health[-1]["status"], "DEGRADED")
            self.assertEqual(self.publisher.raw[-1], self.event)
            self.assertEqual((error.outcome.items_published, error.outcome.status), (1, HealthStatus.DEGRADED))

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_http_403_stops_poll_before_next_target(self, profile: MagicMock, keyword: MagicMock) -> None:
        """Open the circuit on an explicit denial instead of issuing another target request."""

        profile.side_effect = AccessDeniedError("Denied")
        with self.assertRaises(AccessDeniedError) as raised:
            self.service.run_poll()
        self.assertEqual(raised.exception.code, "ACCESS_DENIED_HTTP_403")
        keyword.assert_not_called()
        self.assertEqual(self.publisher.health[-1]["status"], "DOWN")

    @patch("tiktok_scraper.service.collect_profile", side_effect=TargetUnavailableError("No observed details"))
    def test_unobserved_source_is_down_not_healthy(self, profile: MagicMock) -> None:
        """Publish source DOWN when no target completed and no valid item was observed."""

        result = self.service.run_poll(["vtv24news"])
        self.assertEqual(result.status, "DOWN")
        self.assertNotIn("last_success_at", self.publisher.health[-1])

    @patch("tiktok_scraper.service.collect_profile")
    def test_unknown_targets_are_rejected_before_browser_use(self, profile: MagicMock) -> None:
        """Reject both an empty selection and an unconfigured account."""

        for selected in ([], ["unknown"]):
            with self.assertRaises(ValueError):
                self.service.run_poll(selected)
        profile.assert_not_called()

    @patch("tiktok_scraper.service.collect_profile")
    def test_unconfirmed_delivery_does_not_publish_success_health(self, profile: MagicMock) -> None:
        """Propagate Kafka failures instead of declaring completed ingestion."""

        profile.return_value = [self.event]
        self.publisher.publish_raw_posts = MagicMock(side_effect=PublishError("Not confirmed"))
        with self.assertRaises(PollExecutionError):
            self.service.run_poll(["vtv24news"])
        self.assertEqual(self.publisher.health, [])

    @patch("tiktok_scraper.service.collect_keyword")
    @patch("tiktok_scraper.service.collect_profile")
    def test_quiet_profiles_all_older_than_cutoff_complete_without_blocking_keywords(
        self, profile: MagicMock, keyword: MagicMock,
    ) -> None:
        """Empty returns from collector (all videos older than cutoff) count as COMPLETE and do not trip search block."""

        profile.return_value = []
        keyword.return_value = [self.event]
        service = TikTokScraperService(
            make_settings(pacing_enabled=False, empty_target_threshold=3),
            {"p1": {"name": "p1"}, "p2": {"name": "p2"}, "p3": {"name": "p3"}},
            self.publisher,
            logging.getLogger("test.tiktok.quiet"),
            browser_runtime=self.service._browser_runtime,
            keywords={"keyword:giá vàng": "giá vàng"},
        )
        result = service.run_poll()
        self.assertEqual((result.targets_requested, result.targets_failed, result.items_published), (4, 0, 1))
        self.assertEqual(result.status, "HEALTHY")
        keyword.assert_called_once()
