"""Verify bounded external verification without operating CAPTCHA controls."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from patchright.sync_api import TimeoutError as PlaywrightTimeoutError
from scraper_shared.control import PollCancelled, PollControl
from test_browser_discovery import fake_page
from tiktok_scraper.browser import check_page_access, wait_for_manual_verification
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import ChallengeRequiredError, CrawlTimeoutError
from tiktok_scraper.timeouts import Deadline


class ManualRecoveryTests(unittest.TestCase):
    """Keep repeated verification waits within one recovery deadline and poll controls."""

    def setUp(self) -> None:
        """Bind a deterministic clock and an offline visible page for each test."""

        self.now = 0.0
        self.page = fake_page()
        self.page.wait_for_timeout.side_effect = self.advance_milliseconds
        self.settings = ScraperSettings(captcha_solver="none", headless=False, challenge_wait_seconds=5)
        clock = patch("tiktok_scraper.browser.time.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        solver = patch("tiktok_scraper.browser.solve_automatically", return_value=False)
        self.solver = solver.start()
        self.addCleanup(solver.stop)
        visible = patch("tiktok_scraper.browser.visible_element", return_value=False)
        visible.start()
        self.addCleanup(visible.stop)

    def advance_milliseconds(self, milliseconds: float) -> None:
        """Advance the fake clock instead of blocking or interacting with a browser."""

        self.now += milliseconds / 1000

    def test_challenge_after_recovery_gets_another_manual_wait(self) -> None:
        """Resume after two externally cleared challenges instead of failing the second."""

        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True, False, True, False, False]), \
                patch("tiktok_scraper.browser.wait_with_jitter") as cooldown:
            with self.assertLogs("scraper.tiktok", "INFO") as logs:
                check_page_access(self.page, self.settings, Deadline.after(30))
        self.assertEqual(self.page.bring_to_front.call_count, 2)
        self.assertEqual(cooldown.call_count, 2)
        self.assertEqual([r.getMessage() for r in logs.records].count("manual_verification_completed"), 2)
        self.assertEqual(self.solver.call_count, 2)
        self.page.mouse.move.assert_not_called()
        self.page.mouse.down.assert_not_called()

    def test_multiple_reappearances_do_not_add_automatic_attempts(self) -> None:
        """Allow another human wait without expanding the old solver invocation limit."""

        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True, False, True, False, True, False, False]), \
                patch("tiktok_scraper.browser.wait_with_jitter"):
            check_page_access(self.page, self.settings, Deadline.after(30))
        self.assertEqual(self.page.bring_to_front.call_count, 3)
        self.assertEqual(self.solver.call_count, 2)

    def test_reappearing_challenge_does_not_reset_manual_deadline(self) -> None:
        """A challenge returning after three seconds has only two seconds left to wait."""

        observations = iter([True, False])
        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=lambda *args: next(observations, True)), \
                patch("tiktok_scraper.browser.wait_with_jitter", side_effect=lambda *args: self.advance_milliseconds(3000)), \
                self.assertRaises(ChallengeRequiredError):
            check_page_access(self.page, self.settings, Deadline.after(30))
        self.assertEqual(self.now, 5)
        self.assertEqual(self.page.bring_to_front.call_count, 2)
        self.assertEqual(self.page.wait_for_timeout.call_count, 4)

    def test_first_challenge_manual_wait_expires(self) -> None:
        """A challenge that never disappears ends with the actionable verification code."""

        with patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                self.assertRaises(ChallengeRequiredError) as raised:
            check_page_access(self.page, self.settings, Deadline.after(30))
        self.assertEqual(raised.exception.code, "CHALLENGE_REQUIRED")
        self.assertEqual(self.now, 5)

    def test_target_and_poll_deadlines_take_precedence(self) -> None:
        """Retain the original timeout code when collection expires before manual waiting."""

        for code in ["TARGET_TIMEOUT", "POLL_TIMEOUT"]:
            with self.subTest(code=code):
                self.now = 0
                with patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                        self.assertRaises(CrawlTimeoutError) as raised:
                    check_page_access(self.page, self.settings, Deadline.after(1, code))
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(self.now, 1)

    def test_observation_timeout_at_manual_deadline_requires_verification(self) -> None:
        """Retain the actionable challenge code when the final DOM read times out."""

        def observe(_page, timeout: float) -> bool:
            """Simulate a blocked DOM read that consumes its bounded timeout."""

            self.advance_milliseconds(timeout * 1000)
            raise PlaywrightTimeoutError("Locator.inner_text: Timeout 0.125ms exceeded. private-sentinel")

        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=observe):
            with self.assertLogs("scraper.tiktok", "WARNING") as logs, self.assertRaises(ChallengeRequiredError):
                wait_for_manual_verification(self.page, self.settings, Deadline.after(30), until=5)
        self.assertEqual(self.now, 5)
        self.assertNotIn("manual_verification_completed", [record.getMessage() for record in logs.records])
        self.assertNotIn("private-sentinel", str([getattr(record, "failure_diagnostic", None) for record in logs.records]))

    def test_observation_timeout_keeps_target_and_poll_deadline_precedence(self) -> None:
        """A stalled manual observation must not hide the earlier collection deadline."""

        def observe(_page, timeout: float) -> bool:
            """Simulate an unresponsive DOM throughout the bounded manual wait."""

            self.advance_milliseconds(timeout * 1000)
            raise PlaywrightTimeoutError("Locator.inner_text: Timeout 1000ms exceeded")

        for code in ["TARGET_TIMEOUT", "POLL_TIMEOUT"]:
            self.now = 0
            self.page.bring_to_front.reset_mock()
            with self.subTest(code=code), patch("tiktok_scraper.browser.page_has_challenge", side_effect=observe), self.assertRaises(CrawlTimeoutError) as raised:
                wait_for_manual_verification(self.page, self.settings, Deadline.after(1, code), until=5)
            self.assertEqual(raised.exception.code, code)

    def test_observation_timeout_does_not_confirm_external_completion(self) -> None:
        """Retry an unavailable observation and complete only after a successful clear read."""

        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=[PlaywrightTimeoutError("timeout"), False]), \
                self.assertLogs("scraper.tiktok", "INFO") as logs:
            wait_for_manual_verification(self.page, self.settings, Deadline.after(30), until=5)
        self.assertEqual([record.getMessage() for record in logs.records].count("manual_verification_completed"), 1)
        self.assertEqual(self.now, 0.5)

    def test_expired_shared_deadline_does_not_start_another_wait(self) -> None:
        """Do not grant a fresh manual window after the cooldown consumes it."""

        with patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True, False, True]), \
                patch("tiktok_scraper.browser.wait_with_jitter", side_effect=lambda *args: self.advance_milliseconds(6000)), \
                self.assertRaises(ChallengeRequiredError):
            check_page_access(self.page, self.settings, Deadline.after(30))
        self.page.bring_to_front.assert_called_once()
        self.page.wait_for_timeout.assert_not_called()

    def test_headless_or_disabled_manual_wait_fails_without_waiting(self) -> None:
        """Avoid hidden human waits when no usable verification window is configured."""

        for settings in [replace(self.settings, headless=True), replace(self.settings, challenge_wait_seconds=0)]:
            with self.subTest(settings=settings), patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                    self.assertRaises(ChallengeRequiredError):
                check_page_access(self.page, settings, Deadline.after(30))
        self.page.bring_to_front.assert_not_called()
        self.page.wait_for_timeout.assert_not_called()

    def test_cancellation_interrupts_manual_wait(self) -> None:
        """Honor cooperative cancellation without waiting for the verification deadline."""

        control = PollControl()
        control.start()

        def cancel(timeout: float) -> None:
            """Request cancellation from the cooperative wait rather than its unused fallback."""

            self.advance_milliseconds(timeout * 1000)
            control.request("cancel", 1)

        with control.bind(), patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                patch.object(control.condition, "wait", side_effect=cancel) as waiting, \
                self.assertRaises(PollCancelled):
            check_page_access(self.page, self.settings, Deadline.after(30))
        waiting.assert_called_once()
        self.page.wait_for_timeout.assert_not_called()

    def test_no_challenge_does_not_wait_or_call_solver(self) -> None:
        """Keep ordinary collection free of verification work."""

        with patch("tiktok_scraper.browser.page_has_challenge", return_value=False):
            check_page_access(self.page, self.settings, Deadline.after(30))
        self.solver.assert_not_called()
        self.page.bring_to_front.assert_not_called()

    def test_automatic_solve_does_not_log_manual_verification_warning(self) -> None:
        """Emit manual_verification_required warning only when automatic solving fails."""

        settings = replace(self.settings, challenge_pause_min_seconds=0, challenge_pause_max_seconds=0)
        with (
            patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True]),
            patch("tiktok_scraper.browser.solve_automatically", return_value=True),
            self.assertLogs("scraper.tiktok", level="INFO") as captured,
        ):
            check_page_access(self.page, settings, Deadline.after(30))
        messages = [record.getMessage() for record in captured.records]
        self.assertIn("challenge_detected", messages)
        self.assertIn("automatic_verification_completed", messages)
        self.assertNotIn("manual_verification_required", messages)

    def test_failed_automatic_solve_logs_manual_verification_warning(self) -> None:
        """Emit manual_verification_required warning when falling back to manual recovery."""

        settings = replace(self.settings, challenge_pause_min_seconds=0, challenge_pause_max_seconds=0)
        with (
            patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True, False]),
            patch("tiktok_scraper.browser.solve_automatically", return_value=False),
            self.assertLogs("scraper.tiktok", level="WARNING") as captured,
        ):
            check_page_access(self.page, settings, Deadline.after(30))
        messages = [record.getMessage() for record in captured.records]
        self.assertIn("manual_verification_required", messages)


if __name__ == "__main__":
    unittest.main()
