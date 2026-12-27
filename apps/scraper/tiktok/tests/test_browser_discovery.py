"""Exercise browser safety and experiment-derived discovery without contacting TikTok."""

import fcntl
import logging
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from patchright.sync_api import Error as PatchrightError
from patchright.sync_api import TimeoutError as PatchrightTimeoutError
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from tiktok_scraper.browser import (
    PersistentBrowserRuntime,
    check_page_access,
    launch_options,
    navigate,
    open_browser,
    page_has_challenge,
    setup_session,
    trusted_url,
)
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.discovery import discover_links, read_video_links
from tiktok_scraper.engine import sync_playwright
from tiktok_scraper.errors import (
    AccessDeniedError,
    AuthRequiredError,
    BrowserError,
    ChallengeRequiredError,
    CrawlTimeoutError,
    RateLimitedError,
    TargetUnavailableError,
)
from tiktok_scraper.timeouts import Deadline


def fake_page() -> MagicMock:
    """Return a visible public page fixture with no challenge or password form."""

    page = MagicMock()
    page.url = "https://www.tiktok.com/@vtv24news"
    page.goto.return_value.status = 200
    page.locator.return_value.all.return_value = []
    page.locator.return_value.first.wait_for.side_effect = PlaywrightTimeoutError("Fixture element absent")
    page.locator.return_value.inner_text.return_value = "Public video results"
    return page


class BrowserTests(unittest.TestCase):
    """Keep failures actionable and require a human for verification."""

    def test_origin_validation_and_http_failures(self) -> None:
        """Reject untrusted navigation, redirects, and source rate limiting."""

        page = fake_page()
        settings = ScraperSettings()
        for url in ("http://tiktok.com/", "https://evil.test/", "https://u:p@tiktok.com/", "https://tiktok.com:444/"):
            self.assertFalse(trusted_url(url))
            with self.assertRaises(ValueError):
                navigate(page, url, settings, Deadline.after(10))
        page.goto.return_value.status = 429
        with self.assertRaises(RateLimitedError):
            navigate(page, page.url, settings, Deadline.after(10))
        page.goto.return_value.status = 403
        with self.assertRaises(AccessDeniedError) as denied:
            navigate(page, page.url, settings, Deadline.after(10))
        self.assertEqual(denied.exception.code, "ACCESS_DENIED_HTTP_403")
        page.goto.return_value.status = 404
        with self.assertRaises(TargetUnavailableError) as unavailable:
            navigate(page, page.url, settings, Deadline.after(10))
        self.assertEqual(unavailable.exception.code, "HTTP_404")
        page.goto.return_value.status = 200
        page.url = "https://evil.test/"
        with self.assertRaises(BrowserError):
            navigate(page, "https://www.tiktok.com/", settings, Deadline.after(10))

    def test_navigation_error_exposes_only_a_safe_network_code(self) -> None:
        """Preserve diagnostic network reasons without exposing Playwright request details."""

        page = fake_page()
        page.goto.side_effect = PlaywrightError("net::ERR_ABORTED private-diagnostic-sentinel")
        with self.assertRaises(TargetUnavailableError) as raised:
            navigate(page, page.url, ScraperSettings(), Deadline.after(10))
        self.assertEqual(raised.exception.code, "NAVIGATION_ERR_ABORTED")
        self.assertNotIn("private-diagnostic-sentinel", str(raised.exception))
        self.assertTrue(raised.exception.__suppress_context__)

    def test_http_response_navigation_failure_opens_access_circuit(self) -> None:
        """Stop the poll when Chromium rejects a denied document before returning Response."""

        page = fake_page()
        page.goto.side_effect = PlaywrightError(
            "net::ERR_HTTP_RESPONSE_CODE_FAILURE private-diagnostic-sentinel",
        )
        with self.assertRaises(AccessDeniedError) as raised:
            navigate(page, page.url, ScraperSettings(), Deadline.after(10))
        self.assertEqual(raised.exception.code, "ACCESS_DENIED_HTTP_RESPONSE_FAILURE")
        self.assertNotIn("private-diagnostic-sentinel", str(raised.exception))

    def test_visible_challenge_and_text_markers_are_detected(self) -> None:
        """Ignore hidden widgets but detect experiment-proven slider text."""

        page = fake_page()
        self.assertFalse(page_has_challenge(page, 1))
        page.locator.return_value.inner_text.return_value = "Kéo thanh trượt để xác minh"
        self.assertTrue(page_has_challenge(page, 1))
        page.locator.return_value.inner_text.return_value = "Public results"
        page.locator.return_value.first.wait_for.side_effect = None
        self.assertTrue(page_has_challenge(page, 1))
        page.locator.return_value.all.assert_not_called()

    @patch("tiktok_scraper.captcha.LAYOUT_SETTLE_SECONDS", 0)
    @patch("tiktok_scraper.browser.page_has_challenge", return_value=True)
    def test_headless_challenge_never_attempts_manual_wait_or_solution(self, challenge: MagicMock) -> None:
        """Fail immediately with CHALLENGE_REQUIRED even if a headless wait was configured."""

        page = fake_page()
        with self.assertRaises(ChallengeRequiredError):
            check_page_access(page, ScraperSettings(challenge_wait_seconds=90), Deadline.after(10))
        page.mouse.move.assert_not_called()
        page.wait_for_timeout.assert_not_called()

    @patch("tiktok_scraper.browser.page_has_challenge", side_effect=[True, True, False])
    def test_visible_session_waits_for_human_and_respects_budget(self, challenge: MagicMock) -> None:
        """Resume only after the externally cleared challenge is no longer visible."""

        page = fake_page()
        check_page_access(page, ScraperSettings(captcha_solver="none", challenge_pause_min_seconds=0, challenge_pause_max_seconds=0, headless=False, challenge_wait_seconds=1), Deadline.after(10))
        page.bring_to_front.assert_called_once()
        page.wait_for_timeout.assert_called_once()

    @patch("tiktok_scraper.browser.page_has_challenge", return_value=False)
    def test_login_wall_is_not_reported_as_empty_public_data(self, challenge: MagicMock) -> None:
        """Require manual recovery when a source actually redirects to login."""

        page = fake_page()
        page.url = "https://www.tiktok.com/login"
        with self.assertRaises(AuthRequiredError):
            check_page_access(page, ScraperSettings(), Deadline.after(10))

    def test_persistent_profile_is_locked_across_process_entries(self) -> None:
        """Reject a second browser user before launching Playwright on the same profile."""

        with TemporaryDirectory() as directory:
            path = Path(directory)
            with (path / ".scraper.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaises(BrowserError) as raised:
                    with open_browser(ScraperSettings(session_dir=path), Deadline.after(5)):
                        self.fail("A locked profile must not launch")
                self.assertEqual(raised.exception.code, "SESSION_IN_USE")

    def test_manual_session_requires_a_visible_browser(self) -> None:
        """Reject a setup request that cannot present the owner's verification window."""

        with self.assertRaises(ValueError):
            setup_session(ScraperSettings())

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_gpu_workaround_is_opt_in_and_context_is_closed(self, playwright: MagicMock) -> None:
        """Forward only the configured render switch and close each yielded browser context."""

        launch = playwright.return_value.__enter__.return_value.chromium.launch_persistent_context
        context = launch.return_value
        context.pages = [fake_page()]
        with TemporaryDirectory() as directory:
            for enabled in (False, True):
                settings = ScraperSettings(session_dir=Path(directory), disable_gpu=enabled,
                                           browser_engine="playwright", browser_channel="")
                with open_browser(settings, Deadline.after(5)) as page:
                    self.assertIs(page, context.pages[0])
                self.assertEqual(launch.call_args.kwargs["args"], ["--disable-gpu"] if enabled else [])
        self.assertEqual(context.close.call_count, 2)

    def test_launch_options_keep_upstream_viewport_and_use_real_window_for_patchright(self) -> None:
        """Keep the historical launch for Playwright and drop viewport emulation for Patchright."""

        upstream = launch_options(ScraperSettings(browser_engine="playwright", browser_channel=""), 30)
        self.assertEqual(upstream, {
            "headless": True, "locale": "vi-VN", "timezone_id": "Asia/Ho_Chi_Minh", "timeout": 30000,
            "viewport": {"width": 1280, "height": 900}, "args": [],
        })
        patched = launch_options(ScraperSettings(browser_engine="patchright", browser_channel="chrome",
                                                 disable_gpu=True, headless=False), 12.5)
        self.assertEqual(patched, {
            "headless": False, "locale": "vi-VN", "timezone_id": "Asia/Ho_Chi_Minh", "timeout": 12500,
            "channel": "chrome", "no_viewport": True,
            "args": ["--disable-gpu", "--window-size=1280,1000", "--enable-unsafe-swiftshader"],
        })

    def test_engine_selects_the_driver_and_rejects_unknown_names(self) -> None:
        """Return each driver's own entry point; an unknown name never falls back silently."""

        with patch("playwright.sync_api.sync_playwright") as upstream, \
                patch("patchright.sync_api.sync_playwright") as patched:
            self.assertIs(sync_playwright("playwright"), upstream.return_value)
            self.assertIs(sync_playwright("patchright"), patched.return_value)
        with self.assertRaises(ValueError):
            sync_playwright("selenium")  # type: ignore[arg-type]

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_runtime_launches_the_configured_engine(self, playwright: MagicMock) -> None:
        """Pass the engine to the driver factory and its options to the persistent context."""

        owner = playwright.return_value.start.return_value
        page = fake_page()
        page.is_closed.return_value = False
        owner.chromium.launch_persistent_context.return_value.pages = [page]
        with TemporaryDirectory() as directory:
            runtime = PersistentBrowserRuntime(
                ScraperSettings(session_dir=Path(directory), browser_engine="patchright", browser_channel="chrome"),
                logging.getLogger("test.browser.engine"),
            )
            runtime.start()
            playwright.assert_not_called()
            runtime.run(Deadline.after(5), lambda _page: None)
            runtime.close()
        playwright.assert_called_once_with("patchright")
        kwargs = owner.chromium.launch_persistent_context.call_args.kwargs
        self.assertEqual((kwargs["channel"], kwargs["no_viewport"]), ("chrome", True))
        self.assertNotIn("viewport", kwargs)

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_patchright_disconnect_is_handled_like_playwright(self, playwright: MagicMock) -> None:
        """Treat the patched driver's own error classes as browser failures, not crashes."""

        owner = playwright.return_value.start.return_value
        page = fake_page()
        page.is_closed.return_value = False
        owner.chromium.launch_persistent_context.return_value.pages = [page]
        with TemporaryDirectory() as directory:
            runtime = PersistentBrowserRuntime(
                ScraperSettings(session_dir=Path(directory), browser_engine="patchright"), logging.getLogger("test.browser.engine"),
            )
            runtime.start()
            with self.assertRaises(BrowserError):
                runtime.run(Deadline.after(5), lambda observed: (_ for _ in ()).throw(PatchrightError("Disconnected")))
            runtime.close()
        page.locator.return_value.first.wait_for.side_effect = PatchrightTimeoutError("Hidden")
        page.locator.return_value.inner_text.return_value = "public page"
        self.assertFalse(page_has_challenge(page, 1))

    def test_manual_session_can_close_without_asserting_login(self) -> None:
        """Allow the owner to close a setup window without writing authentication markers."""

        page = fake_page()
        page.is_closed.return_value = True

        @contextmanager
        def browser(settings, budget):
            """Yield a fake visible page that the owner has already closed."""

            yield page

        with patch("tiktok_scraper.browser.open_browser", browser):
            setup_session(ScraperSettings(headless=False))
        page.wait_for_timeout.assert_not_called()


class PersistentBrowserRuntimeTests(unittest.TestCase):
    """Keep one context on one owner thread across independent poll operations."""

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_context_closes_after_normal_run_and_stays_open_on_challenge(self, playwright: MagicMock) -> None:
        """Close Chromium after normal runs to save idle RAM, but keep it open for manual challenge action."""

        owner = playwright.return_value.start.return_value
        context = owner.chromium.launch_persistent_context.return_value
        page = fake_page()
        page.is_closed.return_value = False
        context.pages = [page]
        with TemporaryDirectory() as directory:
            runtime = PersistentBrowserRuntime(
                ScraperSettings(session_dir=Path(directory)), logging.getLogger("test.browser.runtime"),
            )
            runtime.start()
            owner.chromium.launch_persistent_context.assert_not_called()
            thread_ids = [runtime.run(Deadline.after(5), lambda observed: (self.assertIs(observed, page), threading.get_ident())[1])]
            self.assertEqual(context.close.call_count, 1)
            with self.assertRaises(ChallengeRequiredError):
                runtime.run(Deadline.after(5), lambda observed: (_ for _ in ()).throw(ChallengeRequiredError("Verify")))
            # Challenge leaves browser open so operator can solve via noVNC.
            self.assertEqual(context.close.call_count, 1)
            thread_ids.append(runtime.run(Deadline.after(5), lambda observed: (self.assertIs(observed, page), threading.get_ident())[1]))
            self.assertEqual(len(set(thread_ids)), 1)
            self.assertEqual(owner.chromium.launch_persistent_context.call_count, 2)
            self.assertEqual(context.close.call_count, 2)
            runtime.close()
        self.assertEqual(context.close.call_count, 2)
        self.assertEqual(owner.stop.call_count, 2)

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_disconnected_browser_is_recreated_for_the_next_poll(self, playwright: MagicMock) -> None:
        """Fail the interrupted operation and relaunch from the same profile on the next poll."""

        owners = [MagicMock(), MagicMock()]
        playwright.return_value.start.side_effect = owners
        for owner in owners:
            page = fake_page()
            page.is_closed.return_value = False
            owner.chromium.launch_persistent_context.return_value.pages = [page]
        with TemporaryDirectory() as directory:
            runtime = PersistentBrowserRuntime(
                ScraperSettings(session_dir=Path(directory)), logging.getLogger("test.browser.runtime"),
            )
            runtime.start()
            with self.assertRaises(BrowserError):
                runtime.run(Deadline.after(5), lambda page: (_ for _ in ()).throw(PlaywrightError("Disconnected")))
            runtime.run(Deadline.after(5), lambda page: None)
            runtime.close()
        self.assertEqual(playwright.return_value.start.call_count, 2)

    @patch("tiktok_scraper.browser.sync_playwright")
    def test_page_replacement_preserves_context_and_unrelated_pages(self, playwright: MagicMock) -> None:
        """Recycle the owned page on its thread without closing another user's tab."""

        owner = playwright.return_value.start.return_value
        context = owner.chromium.launch_persistent_context.return_value
        old, replacement, unrelated = fake_page(), fake_page(), fake_page()
        old.is_closed.return_value = False
        replacement.is_closed.return_value = False
        context.pages = [old, unrelated]
        context.new_page.return_value = replacement
        with TemporaryDirectory() as directory:
            runtime = PersistentBrowserRuntime(ScraperSettings(session_dir=Path(directory)), logging.getLogger("test.replace"))
            runtime.start()
            try:
                with self.assertRaises(BrowserError) as raised:
                    runtime.replace_page(old, Deadline.after(5))
                self.assertEqual(raised.exception.code, "BROWSER_OWNER_THREAD_REQUIRED")
                def check_replace(page):
                    with patch("tiktok_scraper.browser.page_has_challenge", return_value=True):
                        with self.assertRaises(ChallengeRequiredError):
                            runtime.replace_page(page, Deadline.after(5))
                        old.close.assert_not_called()
                        replaced = runtime.replace_page(page, Deadline.after(5), discard_challenge=True)
                    self.assertIs(replaced, replacement)
                    old.close.assert_called_once()
                    unrelated.close.assert_not_called()
                    context.close.assert_not_called()

                runtime.run(Deadline.after(5), check_replace)
                context.close.assert_called_once()
            finally:
                runtime.close()


class DiscoveryTests(unittest.TestCase):
    """Verify exact target links, separate limits, pointer placement, and bounded stopping."""

    def test_dom_links_are_deduplicated_and_seed_suggestions_excluded(self) -> None:
        """Use stable video IDs rather than raw URL strings for discovery deduplication."""

        page = fake_page()
        page.locator.return_value.evaluate.return_value = ["https://www.tiktok.com/@vtv24news/video/123?lang=vi", "https://www.tiktok.com/@vtv24news/video/123", "https://www.tiktok.com/@other/video/456", "https://evil.test/@other/video/789"]
        self.assertEqual(read_video_links(page, "vtv24news"), [("vtv24news", "123")])
        self.assertEqual(len(read_video_links(page)), 2)

    @patch("tiktok_scraper.discovery.read_video_links", return_value=[("first", "123"), ("second", "456")])
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_search_stops_at_cap_and_encodes_query(self, access: MagicMock, links: MagicMock) -> None:
        """Return no more than the keyword ceiling and avoid unnecessary scrolling."""

        page = fake_page()
        settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0)
        result = discover_links(page, settings, Deadline.after(10), 1, query="iphone duo & test")
        self.assertEqual(result, [("first", "123")])
        self.assertIn("iphone%20duo%20%26%20test", page.goto.call_args.args[0])
        page.mouse.wheel.assert_not_called()

    @patch("tiktok_scraper.discovery.read_video_links")
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_stalled_load_more_keeps_the_links_already_shown(self, access: MagicMock, links: MagicMock) -> None:
        """An unanswered load-more request ends discovery with the visible links instead of failing it."""

        links.side_effect = [[("another", "1"), ("another", "2")], [("another", "1"), ("another", "2"), ("another", "3")]]
        page = fake_page()
        settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0,
                                   scroll_wait_min_seconds=0.01, scroll_wait_max_seconds=0.01, no_progress_checks=5)
        checks = [None, TargetUnavailableError("TikTok item request did not finish", code="RESULTS_LOADING_TIMEOUT")]

        def check() -> None:
            outcome = checks.pop(0)
            if outcome is not None:
                raise outcome

        with self.assertLogs("scraper.tiktok", "INFO") as logs:
            found = discover_links(page, settings, Deadline.after(10), 100, query="topic",
                                   sampler=lambda minimum, maximum: minimum, response_check=check)
        self.assertEqual([video for _, video in found], ["1", "2", "3"])
        self.assertIn("LOAD_MORE_STALLED", [getattr(record, "error_code", None) for record in logs.records])

    @patch("tiktok_scraper.discovery.read_video_links", return_value=[])
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_stall_before_any_link_is_still_a_loading_timeout(self, access: MagicMock, links: MagicMock) -> None:
        """With nothing on the page, a stalled request remains RESULTS_LOADING_TIMEOUT."""

        settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0)

        def check() -> None:
            raise TargetUnavailableError("TikTok item request did not finish", code="RESULTS_LOADING_TIMEOUT")

        with self.assertRaises(TargetUnavailableError) as raised:
            discover_links(fake_page(), settings, Deadline.after(10), 100, query="topic",
                           sampler=lambda minimum, maximum: minimum, response_check=check)
        self.assertEqual(raised.exception.code, "RESULTS_LOADING_TIMEOUT")

    @patch("tiktok_scraper.discovery.read_video_links")
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_caller_can_stop_discovery_once_it_has_seen_enough(self, access: MagicMock, links: MagicMock) -> None:
        """`on_references` returning True ends discovery with OLDER_THAN_CUTOFF instead of scrolling on."""

        links.side_effect = [[("vtv24news", str(index)) for index in range(count)] for count in (3, 6, 9, 12)]
        page = fake_page()
        settings = ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0,
                                   scroll_wait_min_seconds=0.01, scroll_wait_max_seconds=0.01, no_progress_checks=5)
        seen = []

        def enough(references: list) -> bool:
            seen.append(len(references))
            return len(references) >= 6

        with self.assertLogs("scraper.tiktok", "INFO") as logs:
            found = discover_links(page, settings, Deadline.after(10), 100, username="vtv24news",
                                   sampler=lambda minimum, maximum: minimum, on_references=enough)
        self.assertEqual((len(found), seen), (6, [3, 6]))
        self.assertIn("OLDER_THAN_CUTOFF", [getattr(record, "error_code", None) for record in logs.records])

    @patch("tiktok_scraper.discovery.read_video_links", return_value=[("vtv24news", "123")])
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_no_progress_stop_scrolls_inside_the_results_panel(self, access: MagicMock, links: MagicMock) -> None:
        """Reproduce the experiment's panel pointer correction and bounded stagnant scans."""

        page = fake_page()
        settings = ScraperSettings(
            pacing_enabled=False,
            initial_wait_min_seconds=0, initial_wait_max_seconds=0,
            scroll_wait_min_seconds=0.01, scroll_wait_max_seconds=0.01,
            scroll_delta_min=900, scroll_delta_max=900, no_progress_checks=1,
        )
        sampler = MagicMock(side_effect=lambda minimum, maximum: minimum)
        self.assertEqual(discover_links(page, settings, Deadline.after(10), 100, username="vtv24news", sampler=sampler), [("vtv24news", "123")])
        page.mouse.move.assert_called_once_with(800, 650)
        page.mouse.wheel.assert_called_once_with(0, 900)
        page.wait_for_timeout.assert_called_once_with(10)

    @patch("tiktok_scraper.discovery.read_video_links", return_value=[])
    @patch("tiktok_scraper.discovery.check_page_access")
    def test_zero_links_are_not_an_empty_success(self, access: MagicMock, links: MagicMock) -> None:
        """Expose unobserved data instead of claiming the creator has no videos."""

        with self.assertRaises(TargetUnavailableError):
            discover_links(
                fake_page(),
                ScraperSettings(initial_wait_min_seconds=0, initial_wait_max_seconds=0, max_scrolls=0),
                Deadline.after(10), 100, username="vtv24news",
            )

    def test_global_timeout_precedes_discovery(self) -> None:
        """Do not navigate after the global collection budget is exhausted."""

        page = fake_page()
        with self.assertRaises(CrawlTimeoutError):
            discover_links(page, ScraperSettings(), Deadline(0), 100, query="topic")
        page.goto.assert_not_called()
