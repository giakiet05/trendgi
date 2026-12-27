"""Verify media blocking in the real Chrome shipped in the image, against a local page."""

import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from facebook_scraper.browser import block_media
from patchright.sync_api import sync_playwright

PAGE = b"""<html><body><img src="/photo.jpg?oh=1"><img src="/icon.png"><video autoplay muted src="/clip.mp4?x=1"></video>
<link rel="stylesheet" href="/site.css"><script src="/app.js"></script></body></html>"""


class BlockMediaBrowserTests(unittest.TestCase):
    """Count what Chrome really requests with and without blocking."""

    def setUp(self) -> None:
        """Serve a page that references media, a stylesheet and a script."""

        self.requested: list[str] = []
        requested = self.requested

        class Handler(BaseHTTPRequestHandler):
            """Record every path and answer with the page or an empty body."""

            def do_GET(self) -> None:
                """Serve one request."""

                requested.append(self.path.split("?")[0])
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if self.path == "/" else "text/css" if self.path.endswith("css") else "application/octet-stream")
                self.end_headers()
                self.wfile.write(PAGE if self.path == "/" else b"")

            def log_message(self, *args: object) -> None:
                """Keep test output quiet."""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)

    def load(self, *, block: bool) -> set[str]:
        """Load the page once and return the requested paths."""

        self.requested.clear()
        with sync_playwright() as driver:
            browser = driver.chromium.launch(channel="chrome", args=["--no-sandbox"])
            page = browser.new_page()
            if block:
                self.assertTrue(block_media(page))
            # Two navigations: blocking must survive moving to the next target.
            for _ in range(2):
                page.goto(f"http://127.0.0.1:{self.server.server_port}/")
                page.wait_for_timeout(500)
            browser.close()
        return set(self.requested)

    def test_only_media_requests_are_dropped(self) -> None:
        """Without blocking media is fetched; with it only the page, stylesheet and script are."""

        self.assertLessEqual({"/photo.jpg", "/icon.png", "/clip.mp4", "/site.css", "/app.js"}, self.load(block=False))
        blocked = self.load(block=True)
        self.assertFalse(blocked & {"/photo.jpg", "/icon.png", "/clip.mp4"}, blocked)
        self.assertLessEqual({"/", "/site.css", "/app.js"}, blocked)
