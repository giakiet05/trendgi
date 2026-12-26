"""Test safe official API requests without using real credentials or contacting YouTube."""

import json
import traceback
import unittest
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

from youtube_scraper.api_client import NoRedirect, YouTubeApiClient
from youtube_scraper.errors import (
    CrawlTimeoutError,
    TargetUnavailableError,
    YouTubeError,
)
from youtube_scraper.timeouts import Deadline


class ApiClientTests(unittest.TestCase):
    """Check request shape, error classification, redaction, and bounded response reads."""

    def test_timeout_view_can_increase_or_decrease_without_mutating_client(self) -> None:
        """Apply each poll's timeout while preserving the injected transport."""

        response = self.opener.open.return_value.__enter__.return_value
        for timeout in (60, 5):
            response.read1.side_effect = [b'{"items": []}', b""]
            self.client.with_timeout(timeout).get("videos", {}, Deadline.after(120))
            self.assertEqual(self.opener.open.call_args.kwargs["timeout"], timeout)
        response.read1.side_effect = [b'{"items": []}', b""]
        self.client.get("videos", {}, Deadline.after(120))
        self.assertEqual(self.opener.open.call_args.kwargs["timeout"], 30)

    def setUp(self) -> None:
        """Create a replaceable in-memory urllib opener and a fake API key."""

        self.opener = MagicMock()
        self.client = YouTubeApiClient("private-test-key", opener=self.opener, sleep=lambda _s: None)

    def test_official_request_is_encoded_and_timeout_is_bounded(self) -> None:
        """Reuse the experiment's fixed API endpoint while applying the remaining budget."""

        self.opener.open.return_value = BytesIO(b'{"items": []}')
        result = self.client.get("search", {"q": "bão & mưa", "type": "video"}, Deadline.after(5))
        request = self.opener.open.call_args.args[0]
        parsed = urlsplit(request.full_url)
        self.assertEqual(parsed.hostname, "www.googleapis.com")
        self.assertEqual(parse_qs(parsed.query)["q"], ["bão & mưa"])
        self.assertEqual(result, {"items": []})
        self.assertLessEqual(self.opener.open.call_args.kwargs["timeout"], 5)
        self.assertTrue(self.opener.open.return_value.closed)

    def test_missing_key_and_expired_budget_never_open_transport(self) -> None:
        """Reject unusable execution before spending any API quota."""

        with self.assertRaises(YouTubeError) as caught:
            YouTubeApiClient("", opener=self.opener).get("videos", {}, Deadline.after(5))
        self.assertEqual(caught.exception.code, "API_KEY_MISSING")
        with self.assertRaises(CrawlTimeoutError):
            self.client.get("videos", {}, Deadline(0))
        self.opener.open.assert_not_called()
        with self.assertRaises(ValueError):
            self.client.get("https://evil.example/", {}, Deadline.after(5))

    def test_http_failures_are_classified_without_exposing_key_or_response(self) -> None:
        """Do not retain the sensitive HTTPError URL/message in surfaced tracebacks."""

        for status, reason, expected in [
            (403, "quotaExceeded", "QUOTA_EXCEEDED"), (403, "dailyLimitExceeded", "QUOTA_EXCEEDED"),
            (400, "keyInvalid", "API_KEY_INVALID"), (401, "", "API_KEY_INVALID"),
            (403, "forbidden", "API_FORBIDDEN"), (429, "", "RATE_LIMITED"),
            (302, "", "API_REDIRECT_BLOCKED"), (404, "", "TARGET_REQUEST_REJECTED"),
            (500, "", "API_REQUEST_FAILED"),
        ]:
            with self.subTest(status=status, reason=reason):
                body = {"error": {"message": "private-test-key", "errors": [{"reason": reason}]}}
                self.opener.open.side_effect = HTTPError("https://example.invalid/?key=private-test-key", status, "private-test-key", {}, BytesIO(json.dumps(body).encode()))
                with self.assertRaises(YouTubeError) as caught:
                    self.client.get("videos", {}, Deadline.after(5))
                self.assertEqual(caught.exception.code, expected)
                self.assertNotIn("private-test-key", "".join(traceback.format_exception(caught.exception)))
                self.assertTrue(caught.exception.__suppress_context__)

    def test_invalid_json_and_transport_failure_are_safe(self) -> None:
        """Treat malformed/failed requests as explicit target failures, not empty success."""

        for content in (b'not-json', b'[]', b'{}', b'{"items": null}'):
            self.opener.open.return_value = BytesIO(content)
            with self.assertRaises(TargetUnavailableError) as caught:
                self.client.get("videos", {}, Deadline.after(5))
            self.assertEqual(caught.exception.code, "INVALID_API_RESPONSE")
        self.opener.open.side_effect = URLError("private-test-key")
        with self.assertRaises(TargetUnavailableError) as caught:
            self.client.get("videos", {}, Deadline.after(5))
        self.assertNotIn("private-test-key", str(caught.exception))

    def test_slow_response_read_is_checked_against_deadline(self) -> None:
        """Check the deadline after chunks, even when the socket keeps yielding data."""

        now = [0.0]
        response = MagicMock()
        self.opener.open.return_value.__enter__.return_value = response

        def chunk(_size: int) -> bytes:
            """Simulate a response arriving after its total collection budget."""

            now[0] = 2
            return b'{"items": []}'

        response.read1.side_effect = chunk
        with patch("youtube_scraper.timeouts.time.monotonic", side_effect=lambda: now[0]):
            with self.assertRaises(CrawlTimeoutError):
                self.client.get("videos", {}, Deadline(1))
        self.opener.open.return_value.__exit__.assert_called_once()

    def test_redirect_handler_never_forwards_credentials(self) -> None:
        """Refuse urllib redirects regardless of their destination origin."""

        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://evil.example/"))

    def test_retries_http_429_with_backoff_and_succeeds(self) -> None:
        """Retry transient HTTP 429 responses using backoff/Retry-After before succeeding."""

        sleeps: list[float] = []
        client = YouTubeApiClient(
            "private-test-key",
            opener=self.opener,
            rate_limit_retries=2,
            rate_limit_backoff_seconds=(1.5, 4.0),
            sleep=sleeps.append,
        )
        rate_limited = HTTPError("https://example.invalid/", 429, "Too Many Requests", {"Retry-After": "3"}, BytesIO(b"{}"))
        self.opener.open.side_effect = [rate_limited, BytesIO(b'{"items": [{"id": "ok"}]}')]
        result = client.get("videos", {"id": "ok"}, Deadline.after(30))
        self.assertEqual(result, {"items": [{"id": "ok"}]})
        self.assertEqual(sleeps, [3.0])
        self.assertEqual(self.opener.open.call_count, 2)

    def test_search_429_is_not_retried(self) -> None:
        """Spend one search.list call per keyword even when the quota is exhausted."""

        self.opener.open.side_effect = HTTPError("https://example.invalid/", 429, "Too Many Requests", {"Retry-After": "1"}, BytesIO(b"{}"))
        with self.assertRaises(YouTubeError) as caught:
            self.client.get("search", {"q": "test"}, Deadline.after(30))
        self.assertEqual(caught.exception.code, "RATE_LIMITED")
        self.assertEqual(self.opener.open.call_count, 1)
