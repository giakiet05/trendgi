"""Exercise text-only HTTP bounds, redirects and access failures using fake responses."""

from email.message import Message
import io
import time
import unittest
from dataclasses import replace
from unittest.mock import MagicMock
from urllib.error import HTTPError

from scraper_shared.transcripts.http import SafeRedirects, SubtitleHttpClient
from scraper_shared.transcripts.models import TranscriptError, TranscriptSettings


class HttpTests(unittest.TestCase):
    """Prevent subtitle requests from accidentally downloading video or leaking URLs."""

    def setUp(self) -> None:
        """Create a fake opener/response without using the network."""

        self.client = SubtitleHttpClient()
        self.client._opener = MagicMock()
        self.response = self.client._opener.open.return_value.__enter__.return_value
        self.response.status = 200
        self.response.geturl.return_value = "https://www.tiktok.com/caption"
        self.response.headers = Message()
        self.response.headers["Content-Type"] = "text/vtt"
        self.response.read1.side_effect = [b"WEBVTT", b""]
        self.deadline = time.monotonic() + 20

    def test_text_fetch_and_deadline(self) -> None:
        """Accept bounded text, but never start a request after deadline."""

        self.assertEqual(self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True), "WEBVTT")
        self.client._opener.reset_mock()
        with self.assertRaises(TranscriptError):
            self.client.fetch("https://www.tiktok.com/caption", 0)
        self.client._opener.open.assert_not_called()

    def test_unsafe_and_media_urls_never_issue_requests(self) -> None:
        """Reject arbitrary hosts, embedded credentials, ports, media paths and unsafe redirects."""

        for url in ("http://www.tiktok.com/text", "https://127.0.0.1/text", "https://tiktok.com.evil.test/text",
                    "https://user:secret@www.tiktok.com/text", "https://www.tiktok.com:8000/text",
                    "https://www.tiktok.com/video.mp4"):
            with self.subTest(url=url), self.assertRaises(TranscriptError):
                self.client.fetch(url, self.deadline)
        self.client._opener.open.assert_not_called()
        with self.assertRaises(TranscriptError):
            SafeRedirects(TranscriptSettings().allowed_domains).redirect_request(None, None, 302, "redirect", {}, "https://127.0.0.1/private")

    def test_binary_body_never_read_without_advertised_vtt(self) -> None:
        """Check MIME before reading any unknown binary resource."""

        self.response.headers.replace_header("Content-Type", "video/mp4")
        with self.assertRaises(TranscriptError):
            self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True)
        self.response.read.assert_not_called()
        self.response.read1.assert_not_called()

    def test_mislabeled_vtt_requires_signature(self) -> None:
        """Read at most 64 bytes of mislabeled advertised tracks before verifying WebVTT."""

        self.response.headers.replace_header("Content-Type", "video/mp4")
        self.response.read.return_value = b"WEBVTT\n"
        self.response.read1.side_effect = [b"", b""]
        self.assertEqual(self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True,
                                          expected_format="webvtt"), "WEBVTT\n")
        self.response.read.assert_called_once_with(64)
        self.response.read.return_value = b"\x00\x00ftypmp42"
        self.response.read1.reset_mock()
        with self.assertRaises(TranscriptError):
            self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True, expected_format="webvtt")
        self.response.read1.assert_not_called()

    def test_oversize_and_invalid_encoding(self) -> None:
        """Reject oversized or corrupt text while retaining bounded memory."""

        self.response.read1.side_effect = [b"abcdef"]
        self.client.settings = replace(self.client.settings, max_caption_bytes=5)
        with self.assertRaises(TranscriptError) as error:
            self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True)
        self.assertEqual(error.exception.code, "RESOURCE_TOO_LARGE")
        self.response.read1.side_effect = [b"\xff", b""]
        with self.assertRaises(TranscriptError) as error:
            self.client.fetch("https://www.tiktok.com/caption", self.deadline, captions=True)
        self.assertEqual(error.exception.code, "INVALID_TEXT_ENCODING")

    def test_configured_http_policy_is_used_for_requests_and_redirects(self) -> None:
        """Apply headers, socket/chunk bounds and the configured domain list rather than defaults."""

        self.client.settings = replace(self.client.settings, user_agent="FixtureAgent/1", accept_language="en",
                                       socket_timeout_seconds=0.5, read_chunk_bytes=2, allowed_domains=("youtube.com",))
        self.response.geturl.return_value = "https://www.youtube.com/caption"
        self.client.fetch("https://www.youtube.com/caption", self.deadline, captions=True)
        call = self.client._opener.open.call_args
        self.assertEqual(call.kwargs["timeout"], 0.5)
        self.assertEqual(call.args[0].get_header("User-agent"), "FixtureAgent/1")
        self.assertEqual(call.args[0].get_header("Accept-language"), "en")
        self.assertEqual(self.response.read1.call_args_list[0].args[0], 2)
        with self.assertRaises(TranscriptError):
            self.client.fetch("https://www.tiktok.com/caption", self.deadline)
        with self.assertRaises(TranscriptError):
            SafeRedirects(("youtube.com",)).redirect_request(None, None, 302, "redirect", {}, "https://www.tiktok.com/caption")

    def test_page_limit_is_separate_from_caption_limit(self) -> None:
        """Apply the HTML/player response limit without reducing the subtitle response limit."""

        self.client.settings = replace(self.client.settings, max_page_bytes=5, max_caption_bytes=20)
        self.response.read1.side_effect = [b'abcdef', b'']
        with self.assertRaises(TranscriptError) as error:
            self.client.fetch('https://www.tiktok.com/page', self.deadline)
        self.assertEqual(error.exception.code, 'RESOURCE_TOO_LARGE')
        self.response.read1.side_effect = [b'abcdef', b'']
        self.assertEqual(self.client.fetch('https://www.tiktok.com/caption', self.deadline, captions=True), 'abcdef')

    def test_access_errors_are_sanitized(self) -> None:
        """Keep stable access codes without retaining signed URLs or remote error bodies."""

        for status, code in ((403, "ACCESS_DENIED"), (429, "RATE_LIMITED"), (401, "LOGIN_REQUIRED")):
            self.client._opener.open.side_effect = HTTPError("https://www.tiktok.com/caption?signature=private", status, "private", {}, io.BytesIO())
            with self.assertRaises(TranscriptError) as error:
                self.client.fetch("https://www.tiktok.com/caption", self.deadline)
            self.assertEqual(str(error.exception), code)
