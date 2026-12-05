"""Distinguish unavailable layout observations without influencing CAPTCHA solving."""

import json
import unittest
from unittest.mock import MagicMock, patch

from patchright.sync_api import Error, TimeoutError
from scraper_shared.logging import JsonFormatter
from tiktok_scraper.captcha import solve_challenge
from tiktok_scraper.challenge_observation import log_unidentified_challenge
from tiktok_scraper.timeouts import Deadline
from trend_contracts.run_logs import MemoryRunLogSink, RunLogHandler


class ChallengeObservationTests(unittest.TestCase):
    """Keep absent, changed and unavailable evidence distinct and payload-free."""

    def test_confirmed_absence_keeps_unknown_layout_event(self) -> None:
        """Report unknown only when a later DOM observation succeeds without a match."""

        page = MagicMock()
        page.locator.return_value.evaluate.return_value = False
        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            log_unidentified_challenge(page, (".fixture",))
        record = logs.records[0]
        self.assertEqual(record.getMessage(), "captcha_layout_unknown")
        self.assertEqual(record.error_code, "CAPTCHA_LAYOUT_UNKNOWN")
        self.assertEqual(record.browser_diagnostic["probe_status"], "observed")
        self.assertFalse(record.browser_diagnostic["known_layout_visible"])
        self.assertEqual(page.locator.return_value.evaluate.call_args_list[0].kwargs["timeout"], 250)
        self.assertEqual(record.browser_diagnostic["page_skeleton"], "InvalidObservation")
        self.assertEqual((record.browser_diagnostic["frame_count"], record.browser_diagnostic["frames"]), (0, []))

    def test_later_match_is_changed_observation_not_confirmed_unknown(self) -> None:
        """Do not retroactively declare the normal detector correct or select a new solver."""

        page = MagicMock()
        page.locator.return_value.evaluate.return_value = True
        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            log_unidentified_challenge(page, (".fixture",))
        self.assertEqual(logs.records[0].getMessage(), "captcha_layout_observation_changed")
        self.assertTrue(logs.records[0].browser_diagnostic["known_layout_visible"])
        page.mouse.move.assert_not_called()
        page.goto.assert_not_called()

    def test_timeout_closed_page_and_invalid_results_are_unavailable(self) -> None:
        """Never turn observation failures or arbitrary payloads into confirmed absence."""

        for failure in [TimeoutError("private-sentinel"), Error("private-sentinel"), RuntimeError("private-sentinel"), None]:
            with self.subTest(error=type(failure).__name__):
                page = MagicMock()
                page.locator.return_value.evaluate.side_effect = failure
                page.locator.return_value.evaluate.return_value = {"body": "private-sentinel"}
                with self.assertLogs("scraper.tiktok", "WARNING") as logs:
                    log_unidentified_challenge(page, (".fixture",))
                record = logs.records[0]
                self.assertEqual(record.error_code, "CAPTCHA_DOM_UNAVAILABLE")
                self.assertIsNone(record.browser_diagnostic["known_layout_visible"])
                self.assertEqual(record.browser_diagnostic["probe_status"], "unavailable")
                self.assertNotIn("private-sentinel", JsonFormatter().format(record))
                self.assertIsNone(record.exc_info)

    def test_failed_observation_is_retained_by_run_logs_and_json_formatter(self) -> None:
        """Keep operational diagnostics visible to both Docker and per-poll logs."""

        page = MagicMock()
        page.locator.return_value.evaluate.side_effect = TimeoutError("private-sentinel")
        with self.assertLogs("scraper.tiktok", "WARNING") as logs:
            log_unidentified_challenge(page, (".fixture",))
        record = logs.records[0]
        payload = json.loads(JsonFormatter().format(record))
        sink = MemoryRunLogSink()
        handler = RunLogHandler(sink, {"poll_id": "fixture-poll"}, batch_size=1)
        try:
            handler.emit(record)
        finally:
            handler.close()
        self.assertEqual(payload["browser_diagnostic"], sink.read()[0]["fields"]["browser_diagnostic"])
        self.assertNotIn("private-sentinel", json.dumps(payload))

    def test_unidentified_solver_result_does_not_change_or_operate_controls(self) -> None:
        """The extra observation explains a failure but never retries or answers a challenge."""

        for observed in [False, True]:
            with self.subTest(observed=observed):
                page, api = MagicMock(), MagicMock()
                page.locator.return_value.evaluate.return_value = observed
                with patch("tiktok_scraper.captcha.locate_captcha", return_value=None), \
                        patch("tiktok_scraper.captcha.answer_challenge") as answer, \
                        self.assertLogs("scraper.tiktok", "WARNING"):
                    result = solve_challenge(page, api, Deadline.after(5), 3, lambda: True, settle_seconds=0)
                self.assertFalse(result)
                answer.assert_not_called()
                api.rotate.assert_not_called()
                page.mouse.down.assert_not_called()


if __name__ == "__main__":
    unittest.main()
