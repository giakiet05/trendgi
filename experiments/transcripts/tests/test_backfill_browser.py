"""Verify browser-only metadata access, media blocking and explicit human-recovery budgets."""

from dataclasses import replace
import time
import unittest
from unittest.mock import MagicMock, patch

from backfill_browser import (BrowserDetailClient, block_media, browser_configuration, browser_transcript_settings,
                              page_batch_size_from_environment)
from scraper_shared.transcripts.models import TranscriptError, TranscriptSettings
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import ChallengeRequiredError, RateLimitedError, AuthRequiredError

URL = 'https://www.tiktok.com/@fixture/video/123456789'


class BrowserBackfillTests(unittest.TestCase):
    """Exercise injected browser/HTTP boundaries without external pages, cookies or credentials."""

    def setUp(self) -> None:
        """Build a synchronous fake runtime and a page containing a bounded hydration script."""

        self.runtime, self.http, self.page = MagicMock(), MagicMock(), MagicMock()
        self.page.url = URL
        self.page.content.return_value = '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">{}</script>'
        self.runtime.run.side_effect = lambda budget, operation: operation(self.page)
        self.browser = ScraperSettings(headless=False, challenge_wait_seconds=120)
        self.settings = TranscriptSettings()
        self.client = BrowserDetailClient(self.runtime, self.http, self.browser, self.settings)
        self.deadline = time.monotonic() + 150

    def test_browser_metadata_keeps_media_blocked_between_attempts(self) -> None:
        """Reuse one context and install its media guard before navigating or verifying a challenge."""

        with patch('backfill_browser.navigate') as navigate, patch('backfill_browser.check_page_access') as access:
            for _ in range(2):
                self.assertIn('__UNIVERSAL', self.client.fetch(URL, self.deadline))
            self.assertEqual(navigate.call_count, 2)
            self.assertGreaterEqual(access.call_count, 2)
        self.page.context.route.assert_called_once_with('**/*', block_media)
        self.page.context.unroute.assert_not_called()
        self.http.fetch.assert_not_called()

    def test_caption_text_uses_existing_bounded_http_client(self) -> None:
        """Keep signed subtitle URLs ephemeral and never navigate the browser to a caption resource."""

        self.http.fetch.return_value = 'WEBVTT'
        self.assertEqual(self.client.fetch('https://www.tiktok.com/sub', self.deadline,
                                          captions=True, expected_format='webvtt'), 'WEBVTT')
        self.runtime.run.assert_not_called()
        self.http.fetch.assert_called_once_with('https://www.tiktok.com/sub', self.deadline,
                                                captions=True, expected_format='webvtt', post_body=None)

    def test_periodic_page_replacement_keeps_the_same_profile_and_media_guard(self) -> None:
        """Recycle the renderer through its owner runtime before processing another bounded batch."""

        self.client.page_batch_size = 1
        replacement = MagicMock()
        replacement.context = self.page.context
        replacement.url = URL
        replacement.content.return_value = self.page.content.return_value
        self.runtime.replace_page.return_value = replacement
        with patch('backfill_browser.navigate') as navigate, patch('backfill_browser.check_page_access'):
            self.client.fetch(URL, self.deadline)
            self.client.fetch(URL, self.deadline)
        self.runtime.replace_page.assert_called_once()
        self.assertIs(navigate.call_args.args[0], replacement)
        self.page.context.route.assert_called_once()

    def test_pending_challenge_prevents_page_replacement(self) -> None:
        """Keep a human-verification page intact rather than dropping it to release renderer memory."""

        self.client._page_attempts = self.client.page_batch_size
        with patch('backfill_browser.check_page_access', side_effect=ChallengeRequiredError('fixture')):
            with self.assertRaises(TranscriptError) as caught:
                self.client.fetch(URL, self.deadline)
        self.assertEqual(caught.exception.code, 'CHALLENGE')
        self.runtime.replace_page.assert_not_called()

    def test_page_batch_size_is_configurable_and_strictly_positive(self) -> None:
        """Validate the memory-management interval without disclosing invalid environment values."""

        for raw in ('0', '-1', 'bad'):
            with patch.dict('os.environ', {'TRANSCRIPT_BACKFILL_BROWSER_PAGE_BATCH_SIZE': raw}):
                with self.assertRaises(ValueError):
                    page_batch_size_from_environment()
        with patch.dict('os.environ', {'TRANSCRIPT_BACKFILL_BROWSER_PAGE_BATCH_SIZE': '10'}):
            self.assertEqual(page_batch_size_from_environment(), 10)

    def test_untrusted_or_nonvideo_navigation_never_opens_browser(self) -> None:
        """Reject foreign pages and prevent a caption client from becoming a general browser proxy."""

        for url in ('https://example.com/video/123', 'https://www.tiktok.com/login', 'http://www.tiktok.com/@fixture/video/123'):
            with self.subTest(url=url), self.assertRaises(TranscriptError):
                self.client.fetch(url, self.deadline)
        self.runtime.run.assert_not_called()

    def test_safe_access_codes_remain_source_failures(self) -> None:
        """Surface unresolved CAPTCHA, login and rate limiting without swallowing browser failures."""

        for error, code in ((ChallengeRequiredError('fixture'), 'CHALLENGE'),
                            (AuthRequiredError('fixture'), 'LOGIN_REQUIRED'),
                            (RateLimitedError('fixture'), 'RATE_LIMITED')):
            self.runtime.run.side_effect = error
            with self.subTest(code=code), self.assertRaises(TranscriptError) as caught:
                self.client.fetch(URL, self.deadline)
            self.assertEqual(caught.exception.code, code)

    def test_html_limit_and_exact_identity_are_enforced(self) -> None:
        """Reject oversized HTML or a different video even when it has a valid hydration script."""

        with patch('backfill_browser.navigate'), patch('backfill_browser.check_page_access'):
            self.client.settings = replace(self.settings, max_page_bytes=10)
            with self.assertRaises(TranscriptError) as caught:
                self.client.fetch(URL, self.deadline)
            self.assertEqual(caught.exception.code, 'RESOURCE_TOO_LARGE')
            self.client.settings = self.settings
            self.page.url = URL + '0'
            with self.assertRaises(TranscriptError) as caught:
                self.client.fetch(URL, self.deadline)
            self.assertEqual(caught.exception.code, 'VIDEO_ID_MISMATCH')

    def test_media_guard_preserves_challenge_images(self) -> None:
        """Block media by resource type or known audio/video suffix without blocking verification images."""

        for kind, url, blocked in (('media', 'https://example.test/resource', True),
                                   ('fetch', 'https://example.test/clip.mp4?signature=fixture', True),
                                   ('image', 'https://example.test/captcha.png', False),
                                   ('document', URL, False)):
            route = MagicMock()
            route.request.resource_type, route.request.url = kind, url
            block_media(route)
            self.assertEqual(route.abort.called, blocked)
            self.assertEqual(route.continue_.called, not blocked)

    def test_visible_verification_budget_is_explicit_and_fingerprinted(self) -> None:
        """Require visible human-verification time and keep cache settings free of profile contents."""

        with self.assertRaises(ValueError):
            browser_transcript_settings(self.settings, replace(self.browser, challenge_wait_seconds=0))
        adjusted = browser_transcript_settings(self.settings, self.browser)
        self.assertEqual(adjusted.timeout_seconds, self.settings.timeout_seconds + 120 + 30)
        self.assertNotIn('session_dir', browser_configuration(self.browser))

    def test_headless_budget_has_no_human_wait_and_uses_a_distinct_cache_mode(self) -> None:
        """Allow invisible execution without carrying a useless human wait or mixing transport fingerprints."""

        for wait in (0, 120):
            browser = replace(self.browser, headless=True, challenge_wait_seconds=wait)
            adjusted = browser_transcript_settings(self.settings, browser)
            self.assertEqual(adjusted.timeout_seconds, self.settings.timeout_seconds + browser.browser_timeout_seconds)
            self.assertEqual(browser_configuration(browser)['mode'], 'tiktok_headless_browser_v1')
        self.assertEqual(browser_configuration(self.browser)['mode'], 'tiktok_visible_browser_v1')

    def test_headless_challenge_does_not_raise_a_window_or_wait_for_a_person(self) -> None:
        """Stop at a challenge before bringing the page forward, waiting or replacing the renderer."""

        from tiktok_scraper.browser import check_page_access

        browser = replace(self.browser, headless=True, challenge_wait_seconds=0)
        with patch('tiktok_scraper.browser.page_has_challenge', return_value=True):
            with self.assertRaises(ChallengeRequiredError):
                check_page_access(self.page, browser, MagicMock())
        self.page.bring_to_front.assert_not_called()
        self.page.wait_for_timeout.assert_not_called()
        self.runtime.replace_page.assert_not_called()
