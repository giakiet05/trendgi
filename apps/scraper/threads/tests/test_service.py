"""Verify browser-to-Kafka orchestration using offline dependency doubles."""

import json
import logging
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.control import PollCancelled, PollControl, checkpoint
from scraper_shared.kafka import PublishError
from scraper_shared.outcomes import PollExecutionError
from test_parser import sample_card
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import (
    AuthRequiredError,
    BrowserOperationTimeoutError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from threads_scraper.parser import card_event
from threads_scraper.service import ThreadsScraperService
from trend_contracts import HealthStatus


class FakePublisher:
    """Capture validated events without creating Kafka clients or network calls."""

    def __init__(self) -> None:
        """Initialize captured raw records and source outcomes."""

        self.raw = []
        self.health = []

    def publish_raw_posts(self, events) -> int:
        """Capture one poll's raw events and return the acknowledged count."""

        records = list(events)
        self.raw.extend(records)
        return len(records)

    def publish_source_health(self, event) -> None:
        """Capture one observed source health event."""

        self.health.append(event)


class ServiceTests(unittest.TestCase):
    """Check success, partial coverage, authentication, and delivery failures."""

    def test_cancel_flush_failure_preserves_confirmed_count(self) -> None:
        """Unconfirmed cancellation flush fails the run rather than claiming clean cancellation."""
        control = PollControl()
        control.start()
        event = card_event(sample_card(), "example", {})
        self.publisher.publish_raw_posts = MagicMock(side_effect=PublishError("delivery failed", acknowledged_count=1))

        def collect(*args, **kwargs):
            """Retain one complete item then stop at the next cooperative boundary."""
            kwargs["on_event"](event)
            control.request("cancel",1)
            checkpoint()

        with control.bind(), patch("threads_scraper.service.collect_profile",side_effect=collect):
            with self.assertRaises(PollExecutionError) as caught:
                self.service.run_poll(["example"])
        self.assertEqual(caught.exception.code,"PUBLISH_FAILED")
        self.assertEqual(caught.exception.outcome.items_published,1)
        self.assertEqual(caught.exception.outcome.targets_failed,0)
        self.assertEqual(self.publisher.health,[])

    def test_cancel_flushes_completed_item_without_source_down(self) -> None:
        """Cancel inside a target, retaining its completed item and no fabricated health."""
        control = PollControl()
        control.start()
        event = card_event(sample_card(), "example", {})

        def collect(*args, **kwargs):
            """Stream one complete item before observing cancellation at the next boundary."""
            kwargs["on_event"](event)
            control.request("cancel", 1)
            checkpoint()

        with control.bind(), patch("threads_scraper.service.collect_profile", side_effect=collect):
            with self.assertRaises(PollCancelled):
                self.service.run_poll(["example"])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(self.publisher.health, [])

    def test_pause_resume_inside_target_does_not_repeat_collection(self) -> None:
        """Resume the same target stack with its item buffer and dedup state intact."""
        control = PollControl()
        control.start()
        event = card_event(sample_card(), "example", {})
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

        with control.bind(), patch("threads_scraper.service.collect_profile", side_effect=collect), patch("threads_scraper.service.collect_keyword", return_value=[]):
            self.service.run_poll(["example"])
        self.assertEqual(failures, [])
        self.assertEqual(self.publisher.raw, [event])
        self.assertEqual(control.state, "RUNNING")

    def test_backend_targets_and_overrides_do_not_change_service_defaults(self) -> None:
        """Collect unconfigured profiles/queries and isolate overrides to one command."""

        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": "@NewCreator", "display_name": "New"},
            {"kind": "KEYWORD", "query": " NEW TOPIC "},
        ], options={"seed_item_limit": 7, "keyword_item_limit": 9, "target_delay_seconds": 0})
        with patch("threads_scraper.service.collect_profile", return_value=[]) as profile, patch("threads_scraper.service.collect_keyword", return_value=[]) as search:
            result = self.service.run_poll(command=command)
            self.assertEqual(result.targets_requested, 2)
            self.assertEqual(profile.call_args.args[1], "newcreator")
            self.assertEqual(profile.call_args.args[2].seed_limit, 7)
            self.assertEqual(search.call_args.args[1], "new topic")
            self.assertEqual(search.call_args.args[2].keyword_limit, 9)
            self.service.run_poll(command=PollCommand(command_id=str(uuid7()), targets=command.targets))
            self.assertEqual(profile.call_args.args[2].seed_limit, 100)
            self.assertEqual(search.call_args.args[2].keyword_limit, 100)
        self.assertNotIn("newcreator", self.service.target_names)

    def setUp(self) -> None:
        """Provide a fresh service, fake browser context, and fake publisher."""

        self.publisher = FakePublisher()
        self.context = MagicMock()
        self.context.__exit__.return_value = False
        self.service = ThreadsScraperService(
            ScraperSettings("example", "private", delay_seconds=0),
            {"example": "example", "other": "other"}, self.publisher,
            logging.getLogger("test.threads.service"),
            browser_factory=lambda _settings, _deadline: self.context,
        )

    def test_ledger_shortens_a_known_profile_only_after_delivery(self) -> None:
        """A delivered profile gets the short window next poll; an undelivered poll records nothing."""

        from scraper_shared.ledger import TargetLedger

        windows = []

        def collect(page, name, settings, **kwargs):
            windows.append(settings.max_age_hours)
            return [card_event(sample_card(), "example", {})]

        with TemporaryDirectory() as directory:
            self.service._ledger = TargetLedger(Path(directory) / "ledger.json", refresh_hours=24)
            with patch("threads_scraper.service.collect_profile", side_effect=collect):
                self.service.run_poll(["example"])
                self.publisher.publish_raw_posts = MagicMock(side_effect=PublishError("down", acknowledged_count=0))
                with self.assertRaises(PollExecutionError):
                    self.service.run_poll(["other"])
            ledger = TargetLedger(Path(directory) / "ledger.json")
            self.assertEqual(ledger.max_age_hours("example", 168), 24)
            self.assertEqual(ledger.max_age_hours("other", 168), 168)
        self.assertEqual(windows, [168, 168])

    @patch("threads_scraper.service.collect_profile")
    def test_mirrors_and_publishes_the_same_events(self, collect) -> None:
        """Use API-supplied poll identity and acknowledge raw records before health."""

        collect.return_value = [card_event(sample_card(), "example", {})]
        with TemporaryDirectory() as directory:
            result = self.service.run_poll(["example"], Path(directory), poll_id="chosen-poll")
            self.assertEqual(result.status, HealthStatus.HEALTHY)
            self.assertEqual(result.poll_id, "chosen-poll")
            self.assertEqual(result.items_published, 1)
            raw = json.loads((result.output_dir / "raw-threads.jsonl").read_text())
            self.assertEqual(raw, self.publisher.raw[0])
            self.assertEqual(self.publisher.health[0]["status"], "HEALTHY")
            self.assertIn("last_success_at", self.publisher.health[0])

    @patch("threads_scraper.service.collect_profile")
    def test_passes_poll_id_to_collector_for_log_correlation(self, collect) -> None:
        """Hand the poll identity to the collector so its stop-reason logs can be filtered per poll."""

        collect.return_value = []
        with TemporaryDirectory() as directory:
            self.service.run_poll(["example"], Path(directory), poll_id="chosen-poll")
        self.assertEqual(collect.call_args.kwargs["poll_id"], "chosen-poll")

    @patch("threads_scraper.service.collect_profile")
    def test_target_failure_keeps_other_target_data(self, collect) -> None:
        """Preserve successful observations and report partial coverage."""

        collect.side_effect = [
            TargetUnavailableError("unavailable"),
            [card_event(sample_card(username="other"), "other", {})],
        ]
        result = self.service.run_poll()
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.targets_failed, 1)
        self.assertEqual(result.items_published, 1)
        self.assertNotIn("last_success_at", self.publisher.health[0])

    def test_auth_and_challenge_failures_emit_down_then_raise(self) -> None:
        """Expose actionable auth failures without fabricating a successful poll."""

        for failure in [AuthRequiredError("login required"), ChallengeRequiredError("verify required")]:
            with self.subTest(code=failure.code):
                self.context.__enter__.side_effect = failure
                with self.assertRaises(type(failure)):
                    self.service.run_poll(["example"])
                self.assertEqual(self.publisher.health[-1]["status"], HealthStatus.DOWN)
                self.assertNotIn("last_success_at", self.publisher.health[-1])

    @patch("threads_scraper.service.collect_profile", side_effect=RateLimitedError("rate limited"))
    def test_rate_limit_stops_remaining_profiles(self, collect) -> None:
        """Avoid further source requests after an explicit rate-limit response."""

        with self.assertRaises(RateLimitedError):
            self.service.run_poll()
        self.assertEqual(collect.call_count, 1)
        self.assertEqual(self.publisher.health[0]["status"], HealthStatus.DOWN)

    def test_unknown_or_empty_selection_never_opens_browser(self) -> None:
        """Reject invalid commands before touching the authenticated session."""

        for selected in [[], ["unknown"]]:
            with self.assertRaises(ValueError):
                self.service.run_poll(selected)
        self.context.__enter__.assert_not_called()
        self.assertEqual(self.publisher.health, [])

    @patch("threads_scraper.service.collect_profile")
    def test_publish_failure_is_not_reported_as_success(self, collect) -> None:
        """Propagate failed Kafka acknowledgment instead of returning COMPLETED."""

        collect.return_value = [card_event(sample_card(), "example", {})]
        with patch.object(self.publisher, "publish_raw_posts", side_effect=PublishError("unconfirmed")):
            with self.assertRaises(PollExecutionError):
                self.service.run_poll(["example"])
        self.assertEqual(self.publisher.health, [])

    @patch("threads_scraper.service.collect_keyword")
    @patch("threads_scraper.service.collect_profile")
    def test_combines_seed_and_keyword_and_deduplicates(self, profile, search) -> None:
        """Run both paths and keep seed provenance for an item also found in search."""

        self.service._keywords = {"keyword:sample": "sample"}
        profile.return_value = [card_event(sample_card(), "example", {})]
        search.return_value = [
            card_event(sample_card(), "example", {}, query="sample"),
            card_event(sample_card("outside", "new_author"), "new_author", {}, query="sample"),
        ]
        result = self.service.run_poll(["example", "keyword:sample"])
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual(result.targets_requested, 2)
        self.assertEqual(result.items_published, 2)
        self.assertEqual([event["discovery"]["scope"] for event in self.publisher.raw], ["seed", "expanded"])
        profile.assert_called_once()
        search.assert_called_once()

    @patch("threads_scraper.service.collect_keyword")
    @patch("threads_scraper.service.collect_profile")
    def test_keyword_only_selection_does_not_collect_seeds(self, profile, search) -> None:
        """Honor an explicitly selected configured query without crawling all profiles."""

        self.service._keywords = {"keyword:sample": "sample"}
        search.return_value = [card_event(sample_card(), "example", {}, query="sample")]
        result = self.service.run_poll(["keyword:sample"])
        self.assertEqual(result.targets_requested, 1)
        profile.assert_not_called()
        search.assert_called_once()

    @patch("threads_scraper.service.collect_keyword", side_effect=RateLimitedError("rate limited"))
    def test_search_rate_limit_emits_down_and_stops(self, search) -> None:
        """Handle search access failures through the same bounded source failure path."""

        self.service._keywords = {"keyword:sample": "sample", "keyword:other": "other"}
        with self.assertRaises(RateLimitedError):
            self.service.run_poll(list(self.service._keywords))
        self.assertEqual(search.call_count, 1)
        self.assertEqual(self.publisher.health[-1]["status"], "DOWN")

    @patch("threads_scraper.service.collect_keyword", side_effect=TargetUnavailableError("empty search"))
    @patch("threads_scraper.service.collect_profile")
    def test_unavailable_search_preserves_seed_data_as_degraded(self, profile, search) -> None:
        """Do not lose seed observations or report complete coverage when search fails."""

        self.service._keywords = {"keyword:sample": "sample"}
        profile.return_value = [card_event(sample_card(), "example", {})]
        result = self.service.run_poll(["example", "keyword:sample"])
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual(result.items_published, 1)
        self.assertEqual(result.targets_failed, 1)

    @patch("threads_scraper.service.collect_profile")
    def test_operation_timeout_preserves_partial_data_and_continues(self, collect) -> None:
        """Retain one target's observations and collect the next target after a DOM timeout."""

        error = BrowserOperationTimeoutError()
        error.events = [card_event(sample_card(), "example", {})]
        collect.side_effect = [error, [card_event(sample_card("other", "other"), "other", {})]]
        result = self.service.run_poll()
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual((result.items_published, result.targets_failed), (2, 1))
        self.assertEqual(collect.call_count, 2)

    @patch("threads_scraper.service.collect_profile")
    def test_target_timeout_preserves_partial_data_and_continues(self, collect) -> None:
        """Keep partial observations and move to the next target with degraded health."""

        error = CrawlTimeoutError("TARGET_TIMEOUT")
        error.events = [card_event(sample_card(), "example", {})]
        collect.side_effect = [error, [card_event(sample_card("other", "other"), "other", {})]]
        result = self.service.run_poll()
        self.assertEqual(result.status, HealthStatus.DEGRADED)
        self.assertEqual((result.items_published, result.targets_failed), (2, 1))
        self.assertEqual(collect.call_count, 2)
        self.context.__exit__.assert_called_once()

    @patch("threads_scraper.service.collect_profile")
    def test_poll_timeout_preserves_partial_data_closes_browser_and_stops(self, collect) -> None:
        """Raise POLL_TIMEOUT only after mirroring and publishing collected observations."""

        error = CrawlTimeoutError("POLL_TIMEOUT")
        error.events = [card_event(sample_card(), "example", {})]
        collect.side_effect = error
        with TemporaryDirectory() as directory:
            with self.assertRaises(CrawlTimeoutError) as caught:
                self.service.run_poll(output_root=Path(directory), poll_id="timed-out")
            raw = json.loads((Path(directory) / "timed-out/raw-threads.jsonl").read_text())
        self.assertEqual(caught.exception.code, "POLL_TIMEOUT")
        self.assertEqual((caught.exception.outcome.items_published, caught.exception.outcome.status), (1, HealthStatus.DEGRADED))
        self.assertEqual(raw, self.publisher.raw[0])
        self.assertEqual(len(self.publisher.raw), 1)
        self.assertEqual(self.publisher.health[0]["status"], HealthStatus.DEGRADED)
        self.assertNotIn("last_success_at", self.publisher.health[0])
        collect.assert_called_once()
        self.context.__exit__.assert_called_once()

    @patch("threads_scraper.service.collect_profile")
    def test_global_timeout_clips_inter_target_delay(self, collect) -> None:
        """Do not start another target after sleeping through the remaining poll budget."""

        now = [0.0]

        def advance(seconds: float) -> None:
            """Advance the fake monotonic clock during the inter-target delay."""

            now[0] += seconds

        self.service._settings = ScraperSettings("example", "private", poll_timeout_seconds=1, delay_seconds=4)
        self.service._sleep = advance
        collect.return_value = [card_event(sample_card(), "example", {})]
        with patch("threads_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
            with self.assertRaises(CrawlTimeoutError) as caught:
                self.service.run_poll()
        self.assertEqual(caught.exception.code, "POLL_TIMEOUT")
        self.assertEqual(now[0], 1)
        collect.assert_called_once()
        self.assertEqual(self.publisher.health[0]["status"], HealthStatus.DEGRADED)

    @patch("threads_scraper.service.collect_profile")
    def test_deduplication_does_not_cross_poll_boundaries(self, collect) -> None:
        """Leave cross-poll consolidation to the processor while retaining new observations."""

        collect.side_effect = [
            [card_event(sample_card(), "example", {})],
            [card_event(sample_card(), "example", {})],
        ]
        first = self.service.run_poll(["example"])
        second = self.service.run_poll(["example"])
        self.assertNotEqual(first.poll_id, second.poll_id)
        self.assertEqual(len(self.publisher.raw), 2)
        self.assertEqual(self.publisher.raw[0]["external_id"], self.publisher.raw[1]["external_id"])
        self.assertNotEqual(self.publisher.raw[0]["event_id"], self.publisher.raw[1]["event_id"])

    @patch("threads_scraper.service.collect_feed")
    @patch("threads_scraper.service.collect_profile")
    def test_backend_command_with_feed_enabled_keeps_command_target_counts(self, profile, feed) -> None:
        """Keep targets_requested aligned with command.targets while collecting the local For You feed."""

        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True)
        profile.return_value = [card_event(sample_card(), "example", {})]
        feed.return_value = [card_event(sample_card("feed-post", "ugc_author"), "ugc_author", {}, feed="for_you")]
        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": "example", "display_name": "Example"},
        ])
        result = self.service.run_poll(command=command)
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual((result.targets_requested, result.targets_failed, result.items_published), (1, 0, 2))
        feed.assert_called_once()

    @patch("threads_scraper.service.collect_feed", side_effect=TargetUnavailableError("feed unavailable"))
    @patch("threads_scraper.service.collect_profile", side_effect=TargetUnavailableError("profile unavailable"))
    def test_backend_command_feed_failure_does_not_exceed_targets_requested(self, profile, feed) -> None:
        """Report DOWN/DEGRADED on feed failures without violating targets_failed <= targets_requested."""

        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True)
        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": "example", "display_name": "Example"},
        ])
        both_failed = self.service.run_poll(command=command)
        self.assertEqual(both_failed.status, HealthStatus.DOWN)
        self.assertEqual((both_failed.targets_requested, both_failed.targets_failed), (1, 1))

        profile.side_effect = None
        profile.return_value = [card_event(sample_card(), "example", {})]
        only_feed_failed = self.service.run_poll(command=command)
        self.assertEqual(only_feed_failed.status, HealthStatus.DEGRADED)
        self.assertEqual((only_feed_failed.targets_requested, only_feed_failed.targets_failed, only_feed_failed.items_published), (1, 0, 1))

    @patch("threads_scraper.service.collect_feed", side_effect=AuthRequiredError("session expired"))
    @patch("threads_scraper.service.collect_profile")
    def test_backend_command_fatal_error_during_feed_respects_requested_target_count(self, profile, feed) -> None:
        """Keep targets_failed bounded when a fatal BrowserError occurs during feed collection."""

        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True)
        profile.return_value = [card_event(sample_card(), "example", {})]
        command = PollCommand(command_id=str(uuid7()), targets=[
            {"kind": "SEED", "target_key": "example", "display_name": "Example"},
        ])
        with self.assertRaises(AuthRequiredError) as caught:
            self.service.run_poll(command=command)
        self.assertEqual(caught.exception.outcome.status, HealthStatus.DEGRADED)
        self.assertEqual((caught.exception.outcome.targets_requested, caught.exception.outcome.targets_failed), (1, 0))

    @patch("threads_scraper.service.time.monotonic")
    @patch("threads_scraper.service.collect_feed", return_value=[])
    @patch("threads_scraper.service.collect_profile")
    def test_feed_interval_skips_the_feed_until_it_is_due(self, profile, feed, monotonic) -> None:
        """Read the feed again only once the interval since its last start has passed; 0 reads it every poll."""

        profile.return_value = [card_event(sample_card(), "example", {})]
        for interval, expected in ((30, [1, 1, 2]), (0, [1, 2, 3])):
            with self.subTest(interval=interval):
                feed.reset_mock()
                self.service._feed_started_at = None
                self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True, feed_interval_minutes=interval)
                runs = []
                for minute in (0, 29, 30):
                    monotonic.return_value = 1000.0 + minute * 60
                    result = self.service.run_poll(command=PollCommand(command_id=str(uuid7()), targets=[
                        {"kind": "SEED", "target_key": "example", "display_name": "Example"},
                    ]))
                    self.assertEqual((result.targets_requested, result.targets_failed), (1, 0))
                    runs.append(feed.call_count)
                self.assertEqual(runs, expected)

    @patch("threads_scraper.service.collect_feed")
    @patch("threads_scraper.service.collect_profile")
    def test_restarts_browser_between_profiles_and_feed(self, profile, feed) -> None:
        """Close Chromium after profile targets and open a fresh session for feed:for_you."""

        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True)
        profile.return_value = [card_event(sample_card(), "example", {})]
        feed.return_value = [card_event(sample_card("feed-post", "ugc_author"), "ugc_author", {}, feed="for_you")]
        result = self.service.run_poll(["example", "feed:for_you"])
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual(result.items_published, 2)
        self.assertEqual(self.context.__enter__.call_count, 2)
        self.assertEqual(self.context.__exit__.call_count, 2)

    @patch("threads_scraper.service.collect_profile")
    def test_restarts_browser_after_configured_target_batch(self, profile) -> None:
        """Split long profile/keyword runs into bounded browser sessions when browser_restart_targets > 0."""

        self.service._seeds = {"p1": "p1", "p2": "p2", "p3": "p3"}
        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, browser_restart_targets=2)
        profile.side_effect = [
            [card_event(sample_card("id1", "p1"), "p1", {})],
            [card_event(sample_card("id2", "p2"), "p2", {})],
            [card_event(sample_card("id3", "p3"), "p3", {})],
        ]
        result = self.service.run_poll(["p1", "p2", "p3"])
        self.assertEqual(result.status, HealthStatus.HEALTHY)
        self.assertEqual(result.items_published, 3)
        self.assertEqual(self.context.__enter__.call_count, 2)
        self.assertEqual(self.context.__exit__.call_count, 2)

    @patch("threads_scraper.service.collect_feed")
    @patch("threads_scraper.service.collect_profile")
    def test_zero_batch_size_keeps_profiles_together_but_still_isolates_feed(self, profile, feed) -> None:
        """Setting browser_restart_targets=0 disables profile chunking while still isolating feed collection."""

        self.service._seeds = {"p1": "p1", "p2": "p2", "p3": "p3"}
        self.service._settings = ScraperSettings("example", "private", delay_seconds=0, feed_enabled=True, browser_restart_targets=0)
        profile.return_value = []
        feed.return_value = []
        self.service.run_poll(["p1", "p2", "p3", "feed:for_you"])
        self.assertEqual(self.context.__enter__.call_count, 2)
        self.assertEqual(self.context.__exit__.call_count, 2)
