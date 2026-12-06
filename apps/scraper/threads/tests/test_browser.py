"""Verify login decisions offline and execute the packaged DOM script locally."""

import unittest
from dataclasses import replace
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright
from scraper_shared.validation import validate_raw_post
from threads_scraper.browser import ensure_authenticated, navigate, open_browser
from threads_scraper.collector import collect_keyword, collect_profile
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import (
    AuthRequiredError,
    BrowserError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    TargetUnavailableError,
)
from threads_scraper.timeouts import Deadline


class LoginTests(unittest.TestCase):
    """Check one-attempt login and safe failure behavior without contacting Threads."""

    def setUp(self) -> None:
        """Prepare a fake browser page and isolated test-only credentials."""

        self.settings = ScraperSettings("example", "test-password", login_timeout_seconds=0.1)
        self.page = MagicMock()
        self.page.url = "https://www.threads.com/login"
        self.page.locator.return_value.count.return_value = 1

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=True)
    def test_reuses_existing_session_without_password_fill(self, _authenticated, _navigate) -> None:
        """Skip login when a live authenticated account indicator is present."""

        ensure_authenticated(self.page, self.settings)
        self.page.locator.return_value.first.fill.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", side_effect=[False, True])
    def test_logs_in_once_and_verifies_result(self, _authenticated, _navigate) -> None:
        """Fill the configured credentials and submit exactly once."""

        ensure_authenticated(self.page, self.settings)
        fills = self.page.locator.return_value.first.fill.call_args_list
        self.assertEqual([call.args[0] for call in fills], ["example", "test-password"])
        self.page.get_by_role.return_value.first.click.assert_called_once()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=False)
    def test_missing_credentials_require_owner_action(self, _authenticated, _navigate) -> None:
        """Return AUTH_REQUIRED without attempting to fill a blank password."""

        with self.assertRaises(AuthRequiredError):
            ensure_authenticated(self.page, replace(self.settings, password=""))
        self.page.locator.return_value.first.fill.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", side_effect=ChallengeRequiredError("verify"))
    def test_security_challenge_stops_automatic_login(self, _authenticated, _navigate) -> None:
        """Do not attempt another login when the platform requests verification."""

        with self.assertRaises(ChallengeRequiredError):
            ensure_authenticated(self.page, self.settings)
        self.page.locator.return_value.first.fill.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=False)
    def test_rejects_untrusted_login_redirect(self, _authenticated, _navigate) -> None:
        """Never fill account credentials on an unexpected browser origin."""

        self.page.url = "https://attacker.example/login"
        with self.assertRaises(AuthRequiredError):
            ensure_authenticated(self.page, self.settings)
        self.page.locator.return_value.first.fill.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=False)
    def test_rejects_insecure_or_ambiguous_login_origins(self, _authenticated, _navigate) -> None:
        """Do not send credentials over HTTP, custom ports, or user-info URLs."""

        for url in (
            "http://www.threads.com/login", "https://www.threads.com:8443/login",
            "https://user@www.threads.com/login", "https://www.threads.com:invalid/login",
        ):
            with self.subTest(url=url):
                self.page.url = url
                with self.assertRaises(AuthRequiredError):
                    ensure_authenticated(self.page, self.settings)
        self.page.locator.return_value.first.fill.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=False)
    def test_redirect_after_username_blocks_password_fill(self, _authenticated, _navigate) -> None:
        """Check the origin again before filling the password or submitting login."""

        def redirect(_value: str, **_kwargs) -> None:
            """Simulate navigation after the username field is filled."""

            self.page.url = "https://attacker.example/login"

        self.page.locator.return_value.first.fill.side_effect = redirect
        with self.assertRaises(AuthRequiredError):
            ensure_authenticated(self.page, self.settings)
        self.assertEqual(self.page.locator.return_value.first.fill.call_count, 1)
        self.assertEqual(self.page.locator.return_value.first.fill.call_args.args, ("example",))
        self.page.get_by_role.return_value.first.click.assert_not_called()

    @patch("threads_scraper.browser.navigate")
    @patch("threads_scraper.browser.session_is_authenticated", return_value=False)
    @patch("threads_scraper.browser.time.monotonic")
    def test_unconfirmed_login_does_not_retry(self, _clock, _authenticated, _navigate) -> None:
        """Bound a rejected login to one submit and expose a safe error."""

        _clock.side_effect = count()
        with self.assertRaises(AuthRequiredError):
            ensure_authenticated(self.page, self.settings)
        self.page.get_by_role.return_value.first.click.assert_called_once()

    @patch("threads_scraper.browser.sync_playwright")
    @patch("threads_scraper.browser.ensure_authenticated", side_effect=PlaywrightError("test-password"))
    def test_playwright_diagnostics_do_not_expose_fill_values(self, _authenticated, _playwright) -> None:
        """Sanitize Playwright errors because its diagnostic text can contain credentials."""

        with TemporaryDirectory() as directory:
            settings = replace(self.settings, session_dir=Path(directory))
            with self.assertRaises(BrowserError) as caught:
                with open_browser(settings):
                    self.fail("Authentication should have failed before yielding a page")
        self.assertNotIn("test-password", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)

    @patch("threads_scraper.browser.sync_playwright")
    def test_poll_timeout_suppresses_sensitive_browser_error_and_closes_context(self, playwright) -> None:
        """Keep credential-bearing Playwright diagnostics out of timeout tracebacks."""

        now = [0.0]

        def expire(_page, _settings, _budget) -> None:
            """Simulate a browser failure arriving after the poll deadline."""

            now[0] = 2
            raise PlaywrightError("test-password")

        with TemporaryDirectory() as directory:
            settings = replace(self.settings, session_dir=Path(directory))
            with patch("threads_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
                with patch("threads_scraper.browser.ensure_authenticated", side_effect=expire):
                    with self.assertRaises(CrawlTimeoutError) as caught:
                        with open_browser(settings, Deadline(1)):
                            self.fail("Expired browser setup must not yield a page")
        self.assertEqual(caught.exception.code, "POLL_TIMEOUT")
        self.assertNotIn("test-password", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        context = playwright.return_value.__enter__.return_value.chromium.launch_persistent_context.return_value
        context.close.assert_called_once()


class BrowserDomTests(unittest.TestCase):
    """Exercise Chromium and the actual packaged extraction script on offline HTML."""

    def test_real_browser_extracts_experiment_shaped_card(self) -> None:
        """Validate DOM-to-contract behavior without making a Threads request."""

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())
                page.set_content("""
                    <title>Example (@example) • Threads</title>
                    <header><div>42 followers</div></header>
                    <article>
                      <a href="https://www.threads.com/@example/post/abc">example</a>
                      <time datetime="2026-10-20T08:00:00Z">1h</time>
                      <p>A visible post</p>
                      <div><button><svg title="Like"></svg></button><span>7</span></div>
                      <div><button><svg title="Reply"></svg></button></div>
                    </article>
                """)
                settings = ScraperSettings("example", "", max_age_hours=0)
                with patch("threads_scraper.collector.navigate"), patch.object(page, "wait_for_timeout"):
                    events = collect_profile(page, "example", settings)
                self.assertEqual(len(events), 1)
                validate_raw_post(events[0])
                self.assertEqual(events[0]["metrics"]["likes"], 7)
                self.assertEqual(events[0]["metrics"]["comments"], 0)
                self.assertIn("A visible post", events[0]["content"]["text"])
            finally:
                browser.close()

    def test_real_browser_search_collects_different_authors(self) -> None:
        """Run the packaged search extraction script across two authors in offline Chromium."""

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())
                page.set_content("""
                    <article>
                      <a href="https://www.threads.com/@first/post/first">first</a>
                      <time datetime="2026-10-20T08:00:00Z">1h</time><p>First topic post</p>
                      <div><button><svg title="Like"></svg></button><span>7</span></div>
                    </article>
                    <article>
                      <a href="https://www.threads.com/@second/post/second">second</a>
                      <time datetime="2026-10-20T08:01:00Z">1h</time><p>Second topic post</p>
                      <div><button><svg title="Like"></svg></button><span>9</span></div>
                    </article>
                """)
                settings = ScraperSettings("account", "")
                with patch("threads_scraper.collector.navigate"), patch.object(page, "wait_for_timeout"):
                    events = collect_keyword(page, "topic", settings)
                self.assertEqual({event["author"]["username"] for event in events}, {"first", "second"})
                for event in events:
                    validate_raw_post(event)
                    self.assertEqual(event["discovery"]["scope"], "expanded")
            finally:
                browser.close()

    def test_real_browser_skips_incomplete_and_embedded_quote_links(self) -> None:
        """Do not assign outer-card metrics to an embedded author's post link."""

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())
                page.set_content("""
                    <article>
                      <a href="https://www.threads.com/@outer/post/outer">
                        <time datetime="2026-10-20T08:00:00Z">1h</time>
                      </a>
                      <p>Outer quote commentary</p>
                      <div><a href="https://www.threads.com/@inner/post/inner">Inner quoted post</a></div>
                      <div><button><svg title="Like"></svg></button><span>7</span></div>
                    </article>
                    <div><a href="https://www.threads.com/@incomplete/post/incomplete">Incomplete card</a></div>
                """)
                settings = ScraperSettings("account", "")
                with patch("threads_scraper.collector.navigate"), patch.object(page, "wait_for_timeout"):
                    events = collect_keyword(page, "topic", settings)
                self.assertEqual([event["external_id"] for event in events], ["outer"])
                self.assertEqual(events[0]["content_type"], "quote")
                self.assertEqual(events[0]["metrics"]["likes"], 7)
            finally:
                browser.close()


class NavigateNetworkResilienceTests(unittest.TestCase):
    """Verify transient net::ERR_* errors retry once and degrade to TargetUnavailableError."""

    def test_retries_once_on_transient_dns_error_and_succeeds(self) -> None:
        """Recover when the second navigation attempt succeeds after ERR_NAME_NOT_RESOLVED."""

        page = MagicMock()
        page.is_closed.return_value = False
        ok_response = MagicMock(status=200)
        page.goto.side_effect = [PlaywrightError("Page.goto: net::ERR_NAME_NOT_RESOLVED"), ok_response]
        navigate(page, "https://www.threads.com/@cotsonggenz.yan", 10.0, retry_delay_seconds=0.0)
        self.assertEqual(page.goto.call_count, 2)

    def test_persistent_dns_error_raises_target_unavailable_not_fatal_browser_error(self) -> None:
        """Isolate persistent net::ERR_* to the failing target instead of killing the poll."""

        page = MagicMock()
        page.is_closed.return_value = False
        page.goto.side_effect = PlaywrightError("Page.goto: net::ERR_NAME_NOT_RESOLVED")
        with self.assertRaises(TargetUnavailableError) as raised:
            navigate(page, "https://www.threads.com/@cotsonggenz.yan", 10.0, retry_delay_seconds=0.0)
        self.assertEqual(raised.exception.code, "NAVIGATION_ERR_NAME_NOT_RESOLVED")
        self.assertEqual(page.goto.call_count, 2)

    def test_non_network_playwright_error_still_propagates(self) -> None:
        """Do not swallow non-network browser errors as target unavailability."""

        page = MagicMock()
        page.is_closed.return_value = False
        page.goto.side_effect = PlaywrightError("Page.goto: Target closed")
        with self.assertRaises(PlaywrightError):
            navigate(page, "https://www.threads.com/@cotsonggenz.yan", 10.0, retry_delay_seconds=0.0)
        self.assertEqual(page.goto.call_count, 1)
