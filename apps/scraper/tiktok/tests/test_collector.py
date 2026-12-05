"""Verify response-driven collection and preservation of partial observations."""

import time
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch

from patchright.sync_api import Error as PatchrightError
from patchright.sync_api import TimeoutError as PatchrightTimeoutError
from test_parser_config import sample_item
from tiktok_scraper.collector import _collect, collect_keyword, collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import (
    AccessDeniedError,
    BrowserError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from tiktok_scraper.responses import TikTokItemCapture
from tiktok_scraper.timeouts import Deadline


class CollectorTests(unittest.TestCase):
    """Keep exact identities and distinguish incomplete response data from healthy output."""

    def setUp(self) -> None:
        """Bind a fake page and deterministic no-wait settings; fixtures are older than the default cutoff."""

        self.page = MagicMock()
        self.settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0, max_age_hours=0)

    def _capture(self, items: list[dict], failure: Exception | None = None) -> TikTokItemCapture:
        """Return a real capture store populated with controlled test items."""

        capture = TikTokItemCapture("/expected")
        capture.items = {str(item["id"]): item for item in items}
        capture.failure = failure
        return capture

    @patch("tiktok_scraper.collector.discover_links")
    def test_driver_failures_keep_safe_public_error_and_log_the_original_type(self, discovery: MagicMock) -> None:
        """Keep timeout/closed-page/general exceptions observable without leaking their raw messages."""

        failures = [PatchrightTimeoutError("Locator.evaluate: Timeout 30000ms exceeded. secret-sentinel"),
                    PatchrightError("Page.wait_for_timeout: Target page, context or browser has been closed secret-sentinel"),
                    PatchrightError("secret-sentinel")]
        for failure in failures:
            with self.subTest(error=type(failure).__name__):
                discovery.side_effect = failure
                with self.assertLogs("scraper.tiktok", "WARNING") as logs, self.assertRaises(BrowserError) as raised:
                    collect_profile(self.page, "linhbarbie", self.settings, poll_id="poll-example")
                timed_out = isinstance(failure, PatchrightTimeoutError)
                self.assertEqual(raised.exception.code, "BROWSER_OPERATION_TIMEOUT" if timed_out else "BROWSER_FAILED")
                self.assertEqual(isinstance(raised.exception, TargetUnavailableError), timed_out)
                self.assertIsNone(raised.exception.__cause__)
                self.assertTrue(raised.exception.__suppress_context__)
                diagnostic = logs.records[0].browser_diagnostic
                self.assertEqual(diagnostic["exception_type"], type(failure).__name__)
                self.assertEqual(logs.records[0].poll_id, "poll-example")
                self.assertTrue(diagnostic["stack"])
                self.assertNotIn("secret-sentinel", str(diagnostic))

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_diagnostic_probe_failure_does_not_discard_partial_items(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Preserve confirmed observations and the original public outcome when the page is unobservable."""

        capture_type.return_value = self._capture([sample_item("123", "linhbarbie")])
        self.page.locator.return_value.evaluate.side_effect = PatchrightError("probe-secret")

        def interrupted(*args, **kwargs):
            """Stream one valid response item before a driver failure."""

            kwargs["on_references"]([("linhbarbie", "123")])
            raise PatchrightError("Page.evaluate: Execution context was destroyed; original-secret")

        discovery.side_effect = interrupted
        with self.assertLogs("scraper.tiktok", "WARNING") as logs, self.assertRaises(BrowserError) as raised:
            collect_profile(self.page, "linhbarbie", self.settings)
        self.assertEqual([event["external_id"] for event in raised.exception.events], ["123"])
        self.assertEqual(self.page.remove_listener.call_count, 4)
        diagnostic = logs.records[0].browser_diagnostic
        self.assertEqual(diagnostic["exception_message"], "Execution context was destroyed")
        self.assertEqual(diagnostic["browser"]["probe_status"], "unavailable")
        self.assertNotIn("probe-secret", str(diagnostic))

    @patch("tiktok_scraper.collector.discover_links", side_effect=PatchrightError("Page crashed"))
    def test_diagnostic_time_does_not_change_the_original_budget_outcome(self, discovery: MagicMock) -> None:
        """Keep BROWSER_FAILED when observation consumes the last part of an otherwise valid budget."""

        with patch("time.monotonic", return_value=0) as clock:
            def probe(*args, **kwargs):
                """Advance beyond the deadline after the collection exception has occurred."""

                clock.return_value = 2

            with patch("tiktok_scraper.collector.log_browser_failure", side_effect=probe), self.assertRaises(BrowserError) as raised:
                _collect(self.page, self.settings, Deadline(1), 10, username="linhbarbie")
        self.assertEqual(raised.exception.code, "BROWSER_FAILED")

    @patch("tiktok_scraper.collector._collect", return_value=[])
    def test_seed_and_keyword_have_independent_limits_and_deadlines(self, collect: MagicMock) -> None:
        """Pass each source-specific cap instead of applying the seed ceiling to search."""

        settings = replace(self.settings, seed_limit=3, keyword_limit=7, seed_timeout_seconds=10, keyword_timeout_seconds=20)
        collect_profile(self.page, "linhbarbie", settings)
        self.assertEqual(collect.call_args.args[3], 3)
        self.assertEqual(collect.call_args.args[2].code, "TARGET_TIMEOUT")
        collect_keyword(self.page, "topic", settings)
        self.assertEqual(collect.call_args.args[3], 7)
        global_budget = Deadline.after(1)
        collect_keyword(self.page, "topic", settings, poll_deadline=global_budget)
        self.assertIs(collect.call_args.args[2], global_budget)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("linhbarbie", "123"), ("linhbarbie", "456")])
    def test_missing_response_item_keeps_valid_records_and_reports_incomplete(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Retain a mapped item while reporting a discovered link lacking response data."""

        capture_type.return_value = self._capture([sample_item("123", "linhbarbie")])
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_profile(self.page, "linhbarbie", self.settings)
        self.assertEqual(raised.exception.code, "DETAILS_INCOMPLETE")
        self.assertEqual([item["external_id"] for item in raised.exception.events], ["123"])
        self.page.goto.assert_not_called()
        self.assertEqual(self.page.remove_listener.call_count, 4)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("linhbarbie", "111"), ("linhbarbie", "222")])
    def test_seed_skips_videos_older_than_the_cutoff(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Drop old seed videos without enriching them; keep keyword results of any age."""

        recent = {**sample_item("222", "linhbarbie"), "createTime": str(int(time.time()) - 3600)}
        capture_type.return_value = self._capture([sample_item("111", "linhbarbie"), recent])
        transcripts = MagicMock()
        records = collect_profile(self.page, "linhbarbie", replace(self.settings, max_age_hours=168), transcripts=transcripts)
        self.assertEqual([record["external_id"] for record in records], ["222"])
        self.assertEqual(transcripts.enrich.call_count, 1)
        discovery.return_value = [("linhbarbie", "111")]
        capture_type.return_value = self._capture([sample_item("111", "linhbarbie")])
        self.assertEqual(len(collect_keyword(self.page, "topic", replace(self.settings, max_age_hours=168))), 1)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_profile_asks_discovery_to_stop_after_a_trailing_run_of_old_videos(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Pinned old videos at the top do not stop discovery; five old ones after the recent videos do."""

        now = int(time.time())
        pinned = [sample_item(f"{index}", "linhbarbie") for index in (101, 102, 103)]
        recent = [{**sample_item(f"{index}", "linhbarbie"), "createTime": str(now - 3600)} for index in (201, 202)]
        older = [sample_item(f"{index}", "linhbarbie") for index in range(301, 306)]
        capture_type.return_value = self._capture(pinned + recent + older)
        answers = []

        def discover(page, settings, budget, limit, **kwargs):
            references = [("linhbarbie", item["id"]) for item in pinned + recent + older]
            for count in (3, 5, 9, 10):
                answers.append(kwargs["on_references"](references[:count]))
            return references

        discovery.side_effect = discover
        records = collect_profile(self.page, "linhbarbie", replace(self.settings, max_age_hours=168))
        self.assertEqual(answers, [False, False, False, True])
        self.assertEqual(sorted(record["external_id"] for record in records), ["201", "202"])

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_a_few_missing_details_keep_the_target(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Below half missing the target succeeds with what it has; with most details missing it still fails."""

        references = [("another", f"{index}") for index in range(1, 11)]
        discovery.return_value = references
        capture_type.return_value = self._capture([sample_item(f"{index}", "another") for index in range(1, 10)])
        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            records = collect_keyword(self.page, "topic", self.settings)
        self.assertEqual(len(records), 9)
        self.assertIn("details_partial", [record.getMessage() for record in logs.records])
        capture_type.return_value = self._capture([sample_item(f"{index}", "another") for index in range(1, 5)])
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_keyword(self.page, "topic", self.settings)
        self.assertEqual(raised.exception.code, "DETAILS_INCOMPLETE")

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_soft_blocked_search_is_reopened_and_then_collected(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """An invalid search response with no videos is retried; the second attempt returns results."""

        blocked = self._capture([])
        blocked.invalid_response_count = 1
        ok = self._capture([sample_item("123", "another")])
        capture_type.side_effect = [blocked, ok]
        discovery.side_effect = [TargetUnavailableError("TikTok discovery exposed no validated video links"),
                                 [("another", "123")]]
        with patch("tiktok_scraper.collector.log_browser_failure"), self.assertLogs("scraper.tiktok", "WARNING") as logs:
            records = collect_keyword(self.page, "topic", self.settings)
        self.assertEqual([record["external_id"] for record in records], ["123"])
        self.assertIn("search_soft_blocked", [record.getMessage() for record in logs.records])
        self.assertEqual(discovery.call_count, 2)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", side_effect=TargetUnavailableError("no links"))
    def test_soft_block_retries_are_bounded(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """A search that stays soft-blocked fails after the bounded retries; profiles are never retried."""

        def blocked(*_args):
            capture = self._capture([])
            capture.invalid_response_count = 1
            return capture

        capture_type.side_effect = blocked
        with patch("tiktok_scraper.collector.log_browser_failure"), self.assertRaises(TargetUnavailableError):
            collect_keyword(self.page, "topic", self.settings)
        self.assertEqual(discovery.call_count, 3)
        discovery.reset_mock()
        with patch("tiktok_scraper.collector.log_browser_failure"), self.assertRaises(TargetUnavailableError):
            collect_profile(self.page, "linhbarbie", self.settings)
        self.assertEqual(discovery.call_count, 1)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("linhbarbie", "111")])
    def test_seed_with_only_old_videos_is_not_a_failure(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Return no events instead of TARGET_UNAVAILABLE when every video is too old."""

        capture_type.return_value = self._capture([sample_item("111", "linhbarbie")])
        self.assertEqual(collect_profile(self.page, "linhbarbie", replace(self.settings, max_age_hours=168)), [])

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("another", "123")])
    def test_keyword_uses_observed_author_and_search_response(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Preserve expansion provenance and use the search item response surface."""

        capture_type.return_value = self._capture([sample_item("123", "another")])
        records = collect_keyword(self.page, "iphone duo", self.settings)
        self.assertEqual(records[0]["author"]["username"], "another")
        self.assertEqual(records[0]["discovery"]["query"], "iphone duo")
        self.assertEqual(records[0]["source_specific"]["tiktok"]["item_surface"], "search_general_full_api")
        self.assertEqual(records[0]["source_specific"]["tiktok"]["discovery_surface"], "search_top_web")
        capture_type.assert_called_once_with("/api/search/general/full/")
        self.page.goto.assert_not_called()

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("another", "123")])
    def test_video_override_keeps_video_endpoint_and_provenance(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Use the Video-tab endpoint only when that surface was explicitly selected."""

        capture_type.return_value = self._capture([sample_item("123", "another")])
        records = collect_keyword(self.page, "giá vàng", replace(self.settings, keyword_search_surface="video"))
        capture_type.assert_called_once_with("/api/search/item/full/")
        self.assertEqual(records[0]["source_specific"]["tiktok"]["discovery_surface"], "search_video_web")
        self.assertEqual(records[0]["source_specific"]["tiktok"]["item_surface"], "search_item_full_api")

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", side_effect=TargetUnavailableError("No links"))
    def test_response_denial_wins_over_empty_discovery(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Expose a captured HTTP denial instead of degrading it to an empty target."""

        capture_type.return_value = self._capture([], AccessDeniedError("Denied"))
        with self.assertRaises(AccessDeniedError):
            collect_profile(self.page, "linhbarbie", self.settings)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("linhbarbie", "123")])
    def test_invalid_author_is_not_published(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Reject an item whose owner contradicts its discovered source URL."""

        capture_type.return_value = self._capture([sample_item("123", "wrong")])
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_profile(self.page, "linhbarbie", self.settings)
        self.assertEqual(raised.exception.events, [])

    def test_expired_global_budget_never_starts_discovery(self) -> None:
        """Stop before navigation instead of continuing beyond the global timeout."""

        with self.assertRaises(CrawlTimeoutError):
            collect_profile(self.page, "linhbarbie", self.settings, poll_deadline=Deadline(0))
        self.page.goto.assert_not_called()

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_interrupted_discovery_keeps_streamed_items_and_removes_every_listener(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Preserve observations before an empty panel, even without an external callback."""

        capture_type.return_value = self._capture([sample_item("123", "linhbarbie")])

        def interrupted(*args, **kwargs):
            """Emit an observed reference, then reproduce the stable empty-panel interruption."""

            kwargs["on_references"]([("linhbarbie", "123")])
            raise TargetUnavailableError("Disappeared", code="RESULTS_BECAME_UNAVAILABLE")

        discovery.side_effect = interrupted
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_keyword(self.page, "topic", self.settings)
        self.assertEqual([event["external_id"] for event in raised.exception.events], ["123"])
        self.assertEqual(self.page.remove_listener.call_count, 4)

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", side_effect=TargetUnavailableError("Empty", code="EMPTY_RESULTS_OBSERVED"))
    def test_item_response_contradicting_empty_ui_is_not_a_proven_empty(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Keep contradictory response evidence distinct from an observed empty panel."""

        capture_type.return_value = self._capture([sample_item("123", "linhbarbie")])
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_keyword(self.page, "topic", self.settings)
        self.assertEqual(raised.exception.code, "RESULTS_STATE_INCONSISTENT")

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("linhbarbie", "123")])
    def test_only_unrecovered_response_failure_marks_valid_items_partial(self, discovery: MagicMock, capture_type: MagicMock) -> None:
        """Do not downgrade a valid final response because a prior challenge response was malformed."""

        capture = self._capture([sample_item("123", "linhbarbie")])
        capture.invalid_response_count = 1
        capture_type.return_value = capture
        self.assertEqual(len(collect_keyword(self.page, "topic", self.settings)), 1)
        capture.last_response_invalid = True
        with self.assertRaises(TargetUnavailableError) as raised:
            collect_keyword(self.page, "topic", self.settings)
        self.assertEqual((raised.exception.code, len(raised.exception.events)), ("DETAILS_INCOMPLETE", 1))
