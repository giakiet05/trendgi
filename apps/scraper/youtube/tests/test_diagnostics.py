"""Check original HTTP/parse failure evidence through the official client without requests."""

import io
import unittest
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

from scraper_shared.diagnostics import failure_scope
from scraper_shared.logging import JsonFormatter
from youtube_scraper.api_client import YouTubeApiClient
from youtube_scraper.errors import TargetUnavailableError, YouTubeError
from youtube_scraper.timeouts import Deadline


class YouTubeDiagnosticTests(unittest.TestCase):
    """Retain sanitized original causes without changing quota/auth or retry behavior."""

    def test_http_error_keeps_status_and_original_type_without_the_key(self) -> None:
        """The API contract stays API_KEY_INVALID while operational logs include HTTP 401."""

        opener = MagicMock()
        opener.open.side_effect = HTTPError('https://x/?key=private-sentinel', 401, 'private-sentinel', {}, io.BytesIO(b'{}'))
        client = YouTubeApiClient('private-sentinel', opener=opener)
        with self.assertLogs('scraper.youtube', 'WARNING') as logs, self.assertRaises(YouTubeError) as caught:
            with failure_scope('youtube', 'collection', poll_id='yt-poll', target_id='channel'):
                client.get('videos', {}, Deadline.after(10))
        self.assertEqual(caught.exception.code, 'API_KEY_INVALID')
        diagnostic = logs.records[0].failure_diagnostic
        self.assertEqual((diagnostic['stage'], diagnostic['category'], diagnostic['http_status']), ('navigation', 'auth', 401))
        self.assertEqual(diagnostic['exception_type'], 'HTTPError')
        self.assertEqual(logs.records[0].poll_id, 'yt-poll')
        self.assertNotIn('browser', diagnostic)
        self.assertNotIn('private-sentinel', JsonFormatter().format(logs.records[0]))

    def test_network_timeout_and_invalid_json_keep_existing_public_codes(self) -> None:
        """Expose raw timeout versus parse evidence while retaining safe target errors."""

        for invalid_json in [False, True]:
            with self.subTest(invalid_json=invalid_json):
                opener = MagicMock()
                if invalid_json:
                    opener.open.return_value = io.BytesIO(b'<html>private-sentinel</html>')
                else:
                    opener.open.side_effect = URLError(TimeoutError('private-sentinel'))
                with self.assertLogs('scraper.youtube', 'WARNING') as logs, self.assertRaises(TargetUnavailableError) as caught:
                    YouTubeApiClient('private-sentinel', opener=opener).get('videos', {}, Deadline.after(10))
                self.assertEqual(caught.exception.code, 'INVALID_API_RESPONSE' if invalid_json else 'REQUEST_FAILED')
                self.assertEqual(logs.records[0].failure_diagnostic['category'], 'parse' if invalid_json else 'timeout')
                self.assertNotIn('private-sentinel', JsonFormatter().format(logs.records[0]))
