"""Verify bounded target recovery, progress reports and retained Kafka acknowledgements."""

import json
import logging
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from test_parser_config import sample_item
from test_service import FakePersistentRuntime, FakePublisher
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import (
    AccessDeniedError,
    ChallengeRequiredError,
    RateLimitedError,
    SearchResultsUnverifiedError,
    TargetUnavailableError,
)
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.service import TikTokScraperService


class ReplacingRuntime(FakePersistentRuntime):
    """Track owned page replacements while retaining the same runtime instance."""

    def __init__(self) -> None:
        """Initialize retained page and replacement evidence."""

        super().__init__()
        self.replaced = []

    def replace_page(self, page, budget, *, discard_challenge=False):
        """Replace only the current fixture page; reject an unrelated page."""

        budget.remaining()
        assert page is self.page
        self.replaced.append(page)
        self.page = MagicMock()
        return self.page


def empty_error() -> TargetUnavailableError:
    """Create a fresh ambiguous-empty observation without declaring a rate limit."""

    return TargetUnavailableError("Observed empty search", code="EMPTY_RESULTS_OBSERVED")


class RecoveryTests(unittest.TestCase):
    """Use zero-duration injected pauses to exercise recovery without contacting TikTok."""

    def setUp(self) -> None:
        """Bind isolated report storage, acknowledged publisher and replacing runtime."""

        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings = ScraperSettings(pacing_enabled=False, browsing_enabled=False,
            target_delay_min_seconds=0, target_delay_max_seconds=0,
            recovery_pause_min_seconds=0, recovery_pause_max_seconds=0, rate_limit_pause_seconds=0,
            report_root=Path(self.directory.name))
        self.runtime = ReplacingRuntime()
        self.publisher = FakePublisher()
        self.waits = []
        self.access = patch("tiktok_scraper.browsing.check_page_access").start()
        self.addCleanup(patch.stopall)
        self.event = video_event(sample_item("123"), "vtv24news", 1, utc_now())

    def service(self, count: int, **overrides) -> TikTokScraperService:
        """Create a keyword-only service with optional startup policy overrides."""

        return TikTokScraperService(replace(self.settings, **overrides), {}, self.publisher,
            logging.getLogger("test.recovery"), browser_runtime=self.runtime,
            keywords={f"keyword:topic {index}": f"topic {index}" for index in range(count)},
            sleep=self.waits.append, sampler=lambda minimum, maximum: minimum)

    def report(self) -> list[dict]:
        """Read the sole report created by a test's poll."""

        paths = list(Path(self.directory.name).glob("*/target-outcomes.jsonl"))
        self.assertEqual(len(paths), 1)
        return [json.loads(line) for line in paths[0].read_text().splitlines()]

    @patch("tiktok_scraper.service.collect_keyword")
    def test_empty_chain_recovers_in_order_and_deduplicates(self, collect: MagicMock) -> None:
        """Retry the three suspect targets once, then continue without duplicate publication."""

        collect.side_effect = [empty_error(), empty_error(), empty_error(),
                               [self.event], [self.event], [self.event], [self.event]]
        result = self.service(4).run_poll()
        self.assertEqual((result.status, result.targets_failed, result.items_published), ("HEALTHY", 0, 1))
        self.assertEqual([call.args[1] for call in collect.call_args_list],
                         ["topic 0", "topic 1", "topic 2", "topic 0", "topic 1", "topic 2", "topic 3"])
        self.assertEqual(len(self.runtime.replaced), 1)
        rows = self.report()
        self.assertEqual([len(row["attempts"]) for row in rows], [2, 2, 2, 1])
        self.assertTrue(all(row["state"] == "COMPLETE" for row in rows))
        self.assertEqual(rows[0]["attempts"][0]["error_code"], "EMPTY_RESULTS_OBSERVED")

    @patch("tiktok_scraper.service.collect_keyword")
    def test_first_retry_still_empty_stops_before_remaining_targets(self, collect: MagicMock) -> None:
        """Keep unattempted targets distinct and expose a fatal unverified-search outcome."""

        collect.side_effect = [empty_error(), empty_error(), empty_error(), empty_error()]
        with self.assertRaises(SearchResultsUnverifiedError) as raised:
            self.service(5).run_poll()
        self.assertEqual(collect.call_count, 4)
        self.assertEqual((raised.exception.outcome.targets_failed, raised.exception.outcome.items_published), (3, 0))
        self.assertEqual([row["state"] for row in raised.exception.outcome.targets], ["FAILED"] * 3 + ["NOT_ATTEMPTED"] * 2)
        self.assertEqual([row["state"] for row in self.report()],
                         ["EMPTY_UNVERIFIED"] * 3 + ["NOT_ATTEMPTED"] * 2)

    @patch("tiktok_scraper.service.collect_keyword")
    def test_three_incomplete_targets_without_any_valid_item_open_circuit(self, collect: MagicMock) -> None:
        """Count zero-item incomplete responses as unobserved, not only the explicit empty panel."""

        collect.side_effect = [TargetUnavailableError("Missing item data", code="DETAILS_INCOMPLETE") for _ in range(4)]
        with self.assertRaises(SearchResultsUnverifiedError):
            self.service(5).run_poll()
        self.assertEqual(collect.call_count, 4)

    @patch("tiktok_scraper.service.collect_keyword")
    def test_second_empty_chain_has_no_second_recovery(self, collect: MagicMock) -> None:
        """Stop after a recurring chain while retaining already confirmed data."""

        collect.side_effect = [empty_error(), empty_error(), empty_error(),
                               [self.event], [self.event], [self.event],
                               empty_error(), empty_error(), empty_error()]
        with self.assertRaises(SearchResultsUnverifiedError) as raised:
            self.service(7).run_poll()
        self.assertEqual((len(self.runtime.replaced), collect.call_count), (1, 9))
        self.assertEqual(raised.exception.outcome.items_published, 1)
        self.assertEqual(raised.exception.outcome.status, "DEGRADED")

    @patch("tiktok_scraper.service.collect_keyword")
    def test_data_resets_empty_chain(self, collect: MagicMock) -> None:
        """Avoid opening the circuit for separated ambiguous empty results."""

        collect.side_effect = [empty_error(), empty_error(), [self.event], empty_error(), empty_error()]
        result = self.service(5).run_poll()
        self.assertEqual((result.status, result.targets_failed, result.items_published), ("DEGRADED", 4, 1))
        self.assertEqual(self.runtime.replaced, [])

    @patch("tiktok_scraper.service.collect_keyword")
    def test_rate_limit_waits_and_retries_exact_target_once(self, collect: MagicMock) -> None:
        """Respect server Retry-After and preserve partial data across the retry."""

        error = RateLimitedError("Limited", retry_after_seconds=2)
        error.events = [self.event]
        collect.side_effect = [error, [self.event]]
        result = self.service(1).run_poll()
        self.assertEqual((collect.call_count, sum(self.waits), result.items_published), (2, 2, 1))
        self.assertEqual([call.args[1] for call in collect.call_args_list], ["topic 0", "topic 0"])

    @patch("tiktok_scraper.service.collect_keyword")
    def test_rate_limit_cannot_wait_beyond_poll_deadline(self, collect: MagicMock) -> None:
        """Return RATE_LIMITED without retrying early when the required delay cannot fit."""

        collect.side_effect = RateLimitedError("Limited", retry_after_seconds=100)
        with self.assertRaises(RateLimitedError):
            self.service(2, poll_timeout_seconds=10).run_poll()
        self.assertEqual((collect.call_count, self.waits, self.runtime.replaced), (1, [], []))

    @patch("tiktok_scraper.service.collect_keyword")
    def test_target_limited_twice_fails_alone(self, collect: MagicMock) -> None:
        """Give up on a target after its retry is limited too, pause again, and collect the next one."""

        collect.side_effect = [RateLimitedError("Limited"), RateLimitedError("Limited"), [self.event]]
        result = self.service(2).run_poll()
        self.assertEqual([call.args[1] for call in collect.call_args_list], ["topic 0", "topic 0", "topic 1"])
        self.assertEqual((result.targets_failed, result.items_published, result.rate_limit_pauses), (1, 1, 2))
        self.assertEqual([(row["state"], row["error_code"]) for row in result.targets], [("FAILED", "RATE_LIMITED"), ("COMPLETED", None)])

    @patch("tiktok_scraper.service.collect_keyword")
    def test_rate_limit_pauses_stay_equal_and_are_bounded(self, collect: MagicMock) -> None:
        """Wait the configured pause three times without growing it, and stop the poll at the fourth limit."""

        collect.side_effect = lambda *args, **kwargs: (_ for _ in ()).throw(RateLimitedError("Limited"))
        service = TikTokScraperService(replace(self.settings, rate_limit_pause_seconds=10), {}, self.publisher,
                                       logging.getLogger("test.recovery"), browser_runtime=self.runtime,
                                       keywords={f"keyword:topic {index}": f"topic {index}" for index in range(5)},
                                       sleep=self.waits.append, sampler=lambda minimum, maximum: (minimum + maximum) / 2)
        with self.assertRaises(RateLimitedError) as raised:
            service.run_poll()
        self.assertAlmostEqual(sum(self.waits), 30)
        self.assertEqual(collect.call_count, 4)
        outcome = raised.exception.outcome
        self.assertEqual((outcome.rate_limit_pauses, outcome.targets_failed), (3, 2))
        self.assertEqual([row["state"] for row in outcome.targets], ["FAILED"] * 2 + ["NOT_ATTEMPTED"] * 3)

    @patch("tiktok_scraper.service.collect_keyword")
    def test_empty_search_recovery_does_not_use_up_rate_limit_pauses(self, collect: MagicMock) -> None:
        """Keep the two recoveries independent: a limit after an empty chain is still waited out."""

        collect.side_effect = [empty_error(), empty_error(), empty_error(), [self.event], [self.event], [self.event],
                               RateLimitedError("Limited"), [self.event]]
        result = self.service(4).run_poll()
        self.assertEqual((result.status, result.targets_failed, result.rate_limit_pauses), ("HEALTHY", 0, 1))

    @patch("tiktok_scraper.service.collect_keyword")
    def test_explicit_denial_or_challenge_never_recycles_to_retry(self, collect: MagicMock) -> None:
        """Keep hard access failures and manual verification outside automatic recovery."""

        for error in (AccessDeniedError("Denied"), ChallengeRequiredError("Verify")):
            with self.subTest(code=error.code):
                collect.reset_mock()
                collect.side_effect = error
                with self.assertRaises(type(error)):
                    self.service(2).run_poll()
                self.assertEqual(collect.call_count, 1)
                self.assertEqual(self.runtime.replaced, [])

    @patch("tiktok_scraper.service.collect_keyword")
    def test_partial_target_keeps_counts_and_is_not_an_empty_chain(self, collect: MagicMock) -> None:
        """Retain published data when results become unavailable after an observed item."""

        error = TargetUnavailableError("Disappeared", code="RESULTS_BECAME_UNAVAILABLE")
        error.events = [self.event]
        collect.side_effect = error
        result = self.service(3).run_poll()
        self.assertEqual((result.targets_failed, result.items_published, result.status), (3, 1, "DEGRADED"))
        self.assertEqual(self.runtime.replaced, [])
        self.assertTrue(all(row["state"] == "PARTIAL" for row in self.report()))

    @patch("tiktok_scraper.service.collect_keyword")
    def test_report_failure_stops_before_collection(self, collect: MagicMock) -> None:
        """Expose failed progress persistence rather than silently losing retry evidence."""

        with patch("tiktok_scraper.service._write_jsonl", side_effect=OSError("fixture")):
            with self.assertRaisesRegex(Exception, "persist target progress") as raised:
                self.service(1).run_poll()
        self.assertEqual(raised.exception.code, "PROGRESS_REPORT_FAILED")
        collect.assert_not_called()


class MixedPollRecoveryTests(unittest.TestCase):
    """A poll with profiles keeps collecting them when its searches cannot be verified."""

    setUp = RecoveryTests.setUp
    report = RecoveryTests.report

    @patch("tiktok_scraper.service.collect_profile")
    @patch("tiktok_scraper.service.collect_keyword")
    def test_blocked_search_fails_remaining_keywords_but_profiles_still_run(self, search: MagicMock, profile: MagicMock) -> None:
        """After recovery fails, later keywords fail as SEARCH_RESULTS_UNVERIFIED and the trailing profile is collected."""

        search.side_effect = lambda *args, **kwargs: (_ for _ in ()).throw(empty_error())
        profile.return_value = [self.event]
        keywords = {f"keyword:topic {index}": f"topic {index}" for index in range(5)}
        service = TikTokScraperService(self.settings, {"vtv24news": "vtv24news"}, self.publisher,
                                       logging.getLogger("test.recovery"), browser_runtime=self.runtime, keywords=keywords,
                                       sleep=self.waits.append, sampler=lambda minimum, maximum: minimum)
        result = service.run_poll([*keywords, "vtv24news"])
        self.assertEqual(result.items_published, 1)
        self.assertEqual(result.targets_failed, 5)
        profile.assert_called_once()
        states = {entry["target_id"]: entry["state"] for entry in self.report()}
        self.assertEqual(states["vtv24news"], "COMPLETE")
        self.assertEqual(states["keyword:topic 4"], "FAILED")
        # The last keyword was skipped after the block, not searched.
        self.assertEqual(search.call_count, 4)

