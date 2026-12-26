"""Preserve Facebook failure causes and partial results without touching a live profile."""

import json
import unittest
from unittest.mock import MagicMock, patch

from facebook_scraper.browser import PageSnapshot, check_access, navigate
from facebook_scraper.collector import _Emitter, _guard
from facebook_scraper.config import ScraperSettings
from facebook_scraper.errors import (
    AuthRequiredError,
    BrowserError,
    RateLimitedError,
    TargetUnavailableError,
)
from facebook_scraper.timeouts import Deadline
from patchright.sync_api import Error, TimeoutError
from scraper_shared.diagnostics import failure_scope
from scraper_shared.logging import JsonFormatter


class FacebookDiagnosticTests(unittest.TestCase):
    """Keep navigation/parse/collection evidence while preserving the existing public contract."""

    def test_checkpoint_is_distinguished_from_login_without_changing_public_code(self) -> None:
        """Classify observed checkpoint versus login paths while preserving AUTH_REQUIRED in session mode."""

        for path, category in [('/checkpoint/', 'challenge'), ('/login/', 'auth')]:
            with self.subTest(path=path), patch('facebook_scraper.browser.snapshot', return_value=PageSnapshot('https://www.facebook.com'+path, '', ())):
                with self.assertLogs('scraper.facebook', 'WARNING') as logs, self.assertRaises(AuthRequiredError) as caught:
                    check_access(MagicMock(), ScraperSettings(auth_mode='session'))
                self.assertEqual(caught.exception.code, 'AUTH_REQUIRED')
                self.assertEqual(logs.records[0].failure_diagnostic['category'], category)

    def test_logged_out_targets_that_need_sign_in_fail_alone(self) -> None:
        """Logged out, a login redirect or an unavailable page fails one target; a checkpoint blocks the IP."""

        unavailable = 'Bạn hiện không xem được nội dung này'
        withheld = 'Tài khoản không hiển thị tại Việt Nam'
        for path, text, code in [('/login/?next=x', '', 'LOGIN_REQUIRED'), ('/page', unavailable, 'NOT_PUBLIC'), ('/page', withheld, 'NOT_PUBLIC'),
                                 ('/page', 'Trang này hiện không hiển thị', 'PAGE_NOT_SERVED')]:
            with self.subTest(code=code), patch('facebook_scraper.browser.snapshot', return_value=PageSnapshot('https://www.facebook.com'+path, text, ())):
                with self.assertLogs('scraper.facebook', 'WARNING'), self.assertRaises(TargetUnavailableError) as caught:
                    check_access(MagicMock(), ScraperSettings())
                self.assertEqual(caught.exception.code, code)
        with patch('facebook_scraper.browser.snapshot', return_value=PageSnapshot('https://www.facebook.com/checkpoint/', '', ())):
            with self.assertLogs('scraper.facebook', 'WARNING'), self.assertRaises(RateLimitedError) as blocked:
                check_access(MagicMock(), ScraperSettings())
            self.assertEqual(blocked.exception.code, 'FACEBOOK_THROTTLED')

    def test_navigation_timeout_keeps_original_type_and_public_error_code(self) -> None:
        """Log a raw Patchright timeout without its signed URL or page data."""

        page = MagicMock()
        page.goto.side_effect = TimeoutError('Page.goto: Timeout 30000ms exceeded. private-sentinel')
        with self.assertLogs('scraper.facebook', 'WARNING') as logs, self.assertRaises(TargetUnavailableError) as caught:
            with failure_scope('facebook', 'collection', poll_id='fb-poll', target_id='channel'):
                navigate(page, 'https://www.facebook.com/channel', ScraperSettings(), Deadline.after(10), allowed=lambda url: True)
        self.assertEqual(caught.exception.code, 'NAVIGATION_FAILED')
        original = next(r for r in logs.records if r.failure_diagnostic['stage'] == 'navigation')
        self.assertEqual(original.failure_diagnostic['exception_type'], 'TimeoutError')
        self.assertEqual(original.poll_id, 'fb-poll')
        self.assertNotIn('private-sentinel', JsonFormatter().format(original))

    def test_collection_failure_preserves_partial_events(self) -> None:
        """Retain accumulated records when a driver failure is replaced by BROWSER_FAILED."""

        emitter = _Emitter('channel', None, None, Deadline.after(10), 'fb-poll')
        event = {'external_id': 'fixture-item'}
        emitter.events = {'fixture-item': event}

        def interrupted() -> None:
            """Simulate the driver closing after an earlier streamed observation."""
            raise Error('Page.evaluate: Target page, context or browser has been closed private-sentinel')

        with self.assertLogs('scraper.facebook', 'WARNING') as logs, self.assertRaises(BrowserError) as caught:
            _guard(emitter, emitter.budget, interrupted)
        self.assertEqual(caught.exception.code, 'BROWSER_FAILED')
        self.assertEqual(caught.exception.events, [event])
        self.assertEqual(logs.records[0].failure_diagnostic['category'], 'browser_closed')
        self.assertEqual(logs.records[0].target_id, 'channel')
        self.assertNotIn('private-sentinel', json.dumps(logs.records[0].failure_diagnostic))

    def test_invalid_post_logging_keeps_existing_skip_behavior(self) -> None:
        """A parse failure stays skipped with its original exception type available in logs."""

        emitter = _Emitter('channel', None, None, Deadline.after(10), 'fb-poll')

        def invalid() -> dict:
            """Return no item because the controlled parser fixture is malformed."""
            raise ValueError('private-sentinel')

        with self.assertLogs('scraper.facebook', 'WARNING') as logs:
            self.assertFalse(emitter.emit(invalid))
        self.assertEqual(emitter.invalid, 1)
        self.assertEqual(emitter.events, {})
        self.assertEqual(logs.records[0].failure_diagnostic['stage'], 'parse')
