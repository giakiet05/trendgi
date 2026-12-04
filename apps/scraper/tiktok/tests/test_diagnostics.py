"""Verify useful browser diagnostics remain bounded and contain no raw browser payloads."""

import io
import json
import logging
import unittest
from unittest.mock import MagicMock, patch

from patchright.sync_api import Error, TimeoutError
from patchright.sync_api import sync_playwright as sync_patchright
from scraper_shared.logging import JsonFormatter
from tiktok_scraper.browser import check_page_access
from tiktok_scraper.challenge_observation import log_unidentified_challenge
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.diagnostics import (
    browser_state,
    log_browser_failure,
    safe_message,
    safe_stack,
)
from tiktok_scraper.timeouts import Deadline
from trend_contracts.run_logs import MemoryRunLogSink, RunLogHandler


def open_page() -> MagicMock:
    """Return an observable fake page without launching a browser or retaining HTML."""

    page = MagicMock()
    page.is_closed.return_value = False
    page.context.pages = [page]
    page.context.browser = None
    page.locator.return_value.evaluate.return_value = {"challenge_visible": False, "auth_visible": False}
    return page


class DiagnosticTests(unittest.TestCase):
    """Retain exception origin and state while excluding credentials, URLs and source data."""

    def test_recognized_driver_messages_exclude_payloads(self) -> None:
        """Keep actionable driver reasons even when error call logs contain private data."""

        cases = [
            (TimeoutError("Locator.evaluate: Timeout 30000ms exceeded. Cookie: private-sentinel"),
             ("Locator.evaluate", "Timeout 30000ms exceeded")),
            (Error("Page.wait_for_timeout: Target page, context or browser has been closed\nAuthorization: private-sentinel"),
             ("Page.wait_for_timeout", "Target page, context or browser has been closed")),
            (Error("Page.evaluate: Execution context was destroyed: https://example.test/?token=private-sentinel"),
             ("Page.evaluate", "Execution context was destroyed")),
            (Error("Page.goto: net::ERR_CONNECTION_RESET; password=private-sentinel"),
             ("Page.goto", "net::ERR_CONNECTION_RESET")),
        ]
        for error, expected in cases:
            with self.subTest(error=type(error).__name__, expected=expected):
                self.assertEqual(safe_message(error), expected)
                self.assertNotIn("private-sentinel", str(safe_message(error)))

    def test_unrecognized_messages_and_call_logs_are_withheld(self) -> None:
        """Never preserve arbitrary first-line text or classify a phrase found only in call-log content."""

        for message in ["Cookie: private-sentinel", "Page.evaluate: <html>private-sentinel</html>",
                        "Page.evaluate: private-sentinel\nCall log: Target page, context or browser has been closed"]:
            _operation, safe = safe_message(Error(message))
            self.assertEqual(safe, "Browser operation failed; unrecognized message withheld")
            self.assertNotIn("private-sentinel", safe)

    def test_stack_omits_source_lines_locals_and_absolute_paths(self) -> None:
        """Store only frame locations, even when the failing line contains a secret literal."""

        try:
            raise Error("private-sentinel")
        except Error as error:
            frames = safe_stack(error)
        self.assertTrue(frames)
        self.assertLessEqual(len(frames), 12)
        self.assertEqual(set(frames[-1]), {"file", "function", "line"})
        self.assertEqual(frames[-1]["file"], "test_diagnostics.py")
        self.assertNotIn("private-sentinel", json.dumps(frames))
        self.assertNotIn("/", json.dumps(frames))

    def test_passive_page_state_never_runs_a_solver_or_exposes_extra_dom_fields(self) -> None:
        """Record visible indicators without copying body text or interacting with the page."""

        page = open_page()
        page.locator.return_value.evaluate.return_value = {"challenge_visible": True, "auth_visible": False,
                                                          "body": "private-sentinel"}
        state = browser_state(page)
        self.assertTrue(state["challenge_visible"])
        self.assertIsNone(state["browser_connected"])
        self.assertEqual(state["probe_status"], "observed")
        self.assertNotIn("private-sentinel", json.dumps(state))
        page.goto.assert_not_called()
        page.mouse.move.assert_not_called()
        page.mouse.wheel.assert_not_called()
        self.assertEqual(page.locator.return_value.evaluate.call_args.kwargs["timeout"], 250)

    def test_closed_or_unobservable_page_is_unknown_instead_of_false(self) -> None:
        """Keep absent challenge evidence unavailable and never mask the collection failure."""

        page = open_page()
        page.is_closed.return_value = True
        state = browser_state(page)
        self.assertTrue(state["page_closed"])
        self.assertIsNone(state["challenge_visible"])
        page.locator.assert_not_called()
        page = open_page()
        page.locator.return_value.evaluate.side_effect = TimeoutError("private-sentinel")
        state = browser_state(page)
        self.assertEqual(state["probe_error_type"], "TimeoutError")
        self.assertEqual(state["probe_status"], "unavailable")
        self.assertIsNone(state["auth_visible"])
        self.assertNotIn("private-sentinel", json.dumps(state))

    def test_diagnostic_reaches_stdout_and_poll_logs_with_safe_correlation(self) -> None:
        """Exercise both real logging handlers, including the bounded run-log field conversion."""

        logger = logging.getLogger("scraper.tiktok")
        stream = io.StringIO()
        stdout = logging.StreamHandler(stream)
        stdout.setFormatter(JsonFormatter())
        sink = MemoryRunLogSink()
        run = RunLogHandler(sink, {"poll_id": "test-poll"}, batch_size=1)
        prior_handlers, prior_level, prior_propagate = logger.handlers[:], logger.level, logger.propagate
        logger.handlers, logger.propagate = [stdout, run], False
        logger.setLevel(logging.INFO)
        try:
            try:
                raise TimeoutError("Page.evaluate: Timeout 200ms exceeded. token=private-sentinel")
            except TimeoutError as error:
                log_browser_failure(open_page(), ScraperSettings(), error, operation="collect_profile",
                                    target="test-author", poll_id="test-poll", response={"http_status": 200})
            payload = json.loads(stream.getvalue())
            entries = sink.read(0, 10)
        finally:
            run.close()
            logger.handlers, logger.propagate = prior_handlers, prior_propagate
            logger.setLevel(prior_level)
        diagnostic = payload["browser_diagnostic"]
        self.assertEqual(payload["poll_id"], "test-poll")
        self.assertEqual(payload["target_id"], "test-author")
        self.assertEqual(diagnostic["exception_type"], "TimeoutError")
        self.assertTrue(diagnostic["exception_module"].startswith("patchright."))
        self.assertEqual(diagnostic["exception_message"], "Timeout 200ms exceeded")
        self.assertEqual(entries[0]["fields"]["browser_diagnostic"], diagnostic)
        self.assertNotIn("exception", payload)
        self.assertNotIn("private-sentinel", stream.getvalue())
        self.assertNotIn("private-sentinel", str(entries))


class BrowserDiagnosticFixtureTests(unittest.TestCase):
    """Exercise real Patchright/Chrome state and exceptions using offline, disposable pages."""

    @classmethod
    def setUpClass(cls) -> None:
        """Launch an isolated browser with no existing scraper profile or external requests."""

        cls.driver = sync_patchright().start()
        cls.browser = cls.driver.chromium.launch(channel="chrome", headless=True)

    @classmethod
    def tearDownClass(cls) -> None:
        """Close only this fixture's browser and driver."""

        cls.browser.close()
        cls.driver.stop()

    def test_real_challenge_and_auth_indicators_expose_only_booleans(self) -> None:
        """Read text-only and widget challenges without retaining text or password values."""

        page = self.browser.new_page()
        try:
            for html in ['<p>Verify to continue</p>', '<div id="captcha-verify">Fixture</div>']:
                page.set_content(html + '<input type="password" value="private-sentinel">')
                state = browser_state(page)
                self.assertEqual(state["probe_status"], "observed")
                self.assertTrue(state["challenge_visible"])
                self.assertTrue(state["auth_visible"])
                self.assertTrue(state["browser_connected"])
                self.assertNotIn("private-sentinel", json.dumps(state))
            page.set_content('<p>Public fixture with private-sentinel</p>')
            state = browser_state(page)
            self.assertFalse(state["challenge_visible"])
            self.assertFalse(state["auth_visible"])
        finally:
            page.close()

    def test_real_closed_page_error_retains_safe_driver_operation(self) -> None:
        """Identify an actual closed-page error while its page probe remains unavailable."""

        page = self.browser.new_page()
        page.close()
        with self.assertRaises(Error) as raised:
            page.wait_for_timeout(1)
        operation, message = safe_message(raised.exception)
        self.assertEqual(operation, "Page.wait_for_timeout")
        self.assertEqual(message, "Target page, context or browser has been closed")
        state = browser_state(page)
        self.assertTrue(state["page_closed"])
        self.assertIsNone(state["challenge_visible"])

    def test_real_browser_external_acknowledgment_can_repeat_without_controls(self) -> None:
        """Exercise manual recovery on ordinary offline DOM changed by its own fixture timer."""

        page = self.browser.new_page()
        cooldowns = []
        scheduled = set()

        def waiting(observed_page, timeout):
            """Read the ordinary fixture flag without inspecting or answering a CAPTCHA."""

            pending = observed_page.locator("main").get_attribute("data-waiting", timeout=timeout * 1000) == "true"
            generation = len(cooldowns)
            if pending and generation not in scheduled:
                scheduled.add(generation)
                observed_page.evaluate("() => setTimeout(() => document.querySelector('main').dataset.waiting = 'false', 100)")
            return pending

        def cooldown(*args):
            """Have the fixture request another external acknowledgment once."""

            cooldowns.append(True)
            if len(cooldowns) == 1:
                page.evaluate("""() => {
                    document.querySelector('main').dataset.waiting = 'true';
                }""")

        try:
            page.route("**/*", lambda route: route.fulfill(
                content_type="text/html", body="<main data-waiting='true'>Offline acknowledgment fixture</main>"))
            page.goto("https://www.tiktok.com/@offline-fixture")
            settings = ScraperSettings(captcha_solver="none", headless=False, challenge_wait_seconds=10)
            with patch("tiktok_scraper.browser.page_has_challenge", side_effect=waiting), \
                    patch("tiktok_scraper.browser.wait_with_jitter", side_effect=cooldown), \
                    self.assertLogs("scraper.tiktok", "INFO") as logs:
                check_page_access(page, settings, Deadline.after(15))
            self.assertEqual(len(cooldowns), 2)
            self.assertEqual([r.getMessage() for r in logs.records].count("manual_verification_completed"), 2)
            with self.assertLogs("scraper.tiktok", "WARNING") as logs:
                log_unidentified_challenge(page, (".absent-fixture",))
            self.assertEqual(logs.records[0].error_code, "CAPTCHA_LAYOUT_UNKNOWN")
        finally:
            page.close()
