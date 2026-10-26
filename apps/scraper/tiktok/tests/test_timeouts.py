"""Check deadline selection and actual cancellation of a slow offline navigation."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from tiktok_scraper.browser import navigate, page_has_challenge
from tiktok_scraper.discovery import read_video_links
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import CrawlTimeoutError
from tiktok_scraper.timeouts import Deadline


class SlowHandler(BaseHTTPRequestHandler):
    """Serve a deliberately delayed local response without any external requests."""

    def do_GET(self) -> None:
        """Delay response headers so Chromium must enforce its navigation deadline."""

        time.sleep(0.5)
        self.send_response(200)
        self.end_headers()

    def log_message(self, _format: str, *_args) -> None:
        """Suppress the local fixture's access log; the test asserts its outcome."""


class DeadlineTests(unittest.TestCase):
    """Verify expiration codes and that target deadlines never extend poll budgets."""

    def test_target_uses_earliest_deadline(self) -> None:
        """Prefer the target budget only when it expires before the poll."""

        with patch("tiktok_scraper.timeouts.time.monotonic", return_value=10):
            poll = Deadline.after(60)
            self.assertIs(poll.target(120), poll)
            self.assertIs(poll.target(60), poll)
            target = poll.target(5)
            self.assertEqual((target.expires_at, target.code), (15, "TARGET_TIMEOUT"))
            self.assertEqual(target.timeout(30), 5)
        with patch("tiktok_scraper.timeouts.time.monotonic", return_value=15):
            with self.assertRaises(CrawlTimeoutError) as caught:
                target.remaining()
        self.assertEqual(caught.exception.code, "TARGET_TIMEOUT")

    def test_real_dom_probes_are_bounded_when_challenge_elements_are_absent(self) -> None:
        """Exercise real Chromium DOM reads without unbounded all/count/evaluate_all calls."""

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content('<body>Public results<a href="https://www.tiktok.com/@vtv24news/video/123">Video</a></body>')
                started = time.monotonic()
                self.assertFalse(page_has_challenge(page, 0.1))
                self.assertEqual(read_video_links(page, "vtv24news", 0.5), [("vtv24news", "123")])
                self.assertLess(time.monotonic() - started, 2)
            finally:
                browser.close()

    def test_real_navigation_stops_at_target_timeout(self) -> None:
        """Cancel an in-flight local HTTP request rather than leave collection running."""

        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                try:
                    page = browser.new_page()

                    started = time.monotonic()
                    with patch("tiktok_scraper.browser.trusted_url", return_value=True):
                        with self.assertRaises(CrawlTimeoutError) as caught:
                            navigate(page, f"http://127.0.0.1:{server.server_port}/", ScraperSettings(), Deadline.after(0.1, "TARGET_TIMEOUT"))
                    self.assertEqual(caught.exception.code, "TARGET_TIMEOUT")
                    self.assertTrue(caught.exception.__suppress_context__)
                    self.assertLess(time.monotonic() - started, 2)
                finally:
                    browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
