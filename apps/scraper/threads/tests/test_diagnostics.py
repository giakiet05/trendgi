"""Exercise original Threads failure stages without real sessions or network calls."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from playwright.sync_api import Error, TimeoutError
from scraper_shared.diagnostics import failure_scope
from scraper_shared.logging import JsonFormatter
from threads_scraper.browser import navigate, open_browser
from threads_scraper.config import ScraperSettings
from threads_scraper.errors import BrowserError, RateLimitedError


class ThreadsDiagnosticTests(unittest.TestCase):
    """Separate launch/auth/navigation/cleanup failures while keeping existing public codes."""

    def test_original_driver_stage_is_retained_before_browser_error_wrapping(self) -> None:
        """Retain the original timeout/closed-page type and exclude login fill payloads."""

        for stage in ['launch', 'auth', 'collection', 'cleanup']:
            with self.subTest(stage=stage), TemporaryDirectory() as directory:
                page = MagicMock()
                page.is_closed.return_value = False
                page.context.browser.is_connected.return_value = True
                failure = TimeoutError('Locator.fill: Timeout 30000ms exceeded. private-sentinel')
                with patch('threads_scraper.browser.sync_playwright') as driver, patch('threads_scraper.browser.ensure_authenticated') as auth:
                    context = driver.return_value.__enter__.return_value.chromium.launch_persistent_context.return_value
                    context.pages = [page]
                    if stage == 'launch':
                        driver.return_value.__enter__.return_value.chromium.launch_persistent_context.side_effect = failure
                    elif stage == 'auth':
                        auth.side_effect = failure
                    elif stage == 'cleanup':
                        context.close.side_effect = failure
                    with self.assertLogs('scraper.threads', 'WARNING') as logs, self.assertRaises(BrowserError) as caught:
                        with failure_scope('threads', 'poll', poll_id='threads-poll'):
                            with open_browser(ScraperSettings(username="", password="", session_dir=Path(directory))) as observed:
                                if stage == 'collection':
                                    raise failure
                                self.assertIs(observed, page)
                self.assertEqual(caught.exception.code, 'BROWSER_FAILED')
                diagnostics = [r for r in logs.records if hasattr(r, 'failure_diagnostic') and r.failure_diagnostic['stage'] == stage]
                self.assertTrue(diagnostics)
                self.assertEqual(diagnostics[0].failure_diagnostic['exception_type'], 'TimeoutError')
                self.assertEqual(diagnostics[0].poll_id, 'threads-poll')
                self.assertNotIn('private-sentinel', json.dumps([JsonFormatter().format(r) for r in logs.records]))

    def test_navigation_http_status_and_raw_timeout_remain_distinct(self) -> None:
        """Expose a confirmed HTTP status and original navigation timeout without changing raises."""

        page = MagicMock()
        page.goto.return_value.status = 429
        with self.assertLogs('scraper.threads', 'WARNING') as logs, self.assertRaises(RateLimitedError):
            navigate(page, 'https://www.threads.com/', 30)
        self.assertEqual(logs.records[0].failure_diagnostic['http_status'], 429)
        page.goto.side_effect = TimeoutError('Page.goto: Timeout 30000ms exceeded. private-sentinel')
        with self.assertLogs('scraper.threads', 'WARNING') as logs, self.assertRaises(Error):
            navigate(page, 'https://www.threads.com/', 30)
        self.assertEqual(logs.records[0].failure_diagnostic['stage'], 'navigation')
        self.assertEqual(logs.records[0].failure_diagnostic['category'], 'timeout')
