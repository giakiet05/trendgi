"""Verify actual urllib socket timeout and redirect rejection on a loopback HTTP server."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import time
import unittest
from unittest.mock import patch

from youtube_scraper.api_client import YouTubeApiClient
from youtube_scraper.errors import YouTubeError
from youtube_scraper.timeouts import Deadline


class FixtureHandler(BaseHTTPRequestHandler):
    """Expose deliberately slow or redirected responses without contacting Google."""

    def do_GET(self) -> None:
        """Respond according to the test server's mode, recording no query credentials."""

        self.server.paths.append(self.path.split("?", 1)[0])
        if self.server.mode == "redirect":
            self.send_response(302)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        time.sleep(0.5)

    def log_message(self, _format: str, *_args) -> None:
        """Suppress test-only HTTP access logs so fake request keys are not printed."""


class HttpTests(unittest.TestCase):
    """Exercise real HTTP behavior inside Docker's isolated loopback network."""

    def test_slow_socket_stops_and_redirect_is_not_followed(self) -> None:
        """Keep request time bounded and refuse to follow even a same-origin redirect."""

        for mode, expected in (("slow", {"POLL_TIMEOUT", "REQUEST_FAILED"}), ("redirect", {"API_REDIRECT_BLOCKED"})):
            with self.subTest(mode=mode):
                server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
                server.mode = mode
                server.paths = []
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    with patch("youtube_scraper.api_client.API_ROOT", f"http://127.0.0.1:{server.server_port}"):
                        started = time.monotonic()
                        with self.assertRaises(YouTubeError) as caught:
                            YouTubeApiClient("fixture-key").get("videos", {}, Deadline.after(0.1 if mode == "slow" else 5))
                    self.assertIn(caught.exception.code, expected)
                    self.assertLess(time.monotonic() - started, 2)
                    self.assertEqual(server.paths, ["/videos"])
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=2)
