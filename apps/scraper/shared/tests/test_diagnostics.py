"""Verify cross-source diagnostics are useful, correlated and payload-free."""

import io
import json
import logging
import time
import unittest
from http.client import HTTPException
from unittest.mock import MagicMock
from urllib.error import HTTPError, URLError

from scraper_shared.control import PollControl, current_control
from scraper_shared.diagnostics import (
    browser_state,
    copy_diagnostic_context,
    failure_scope,
    log_failure,
    safe_message,
    safe_target,
)
from scraper_shared.logging import JsonFormatter
from scraper_shared.media import MediaArchiver, MediaError, MediaSettings
from test_media import MemoryStore, image_event
from trend_contracts.run_logs import MemoryRunLogSink, RunLogHandler


class FailureDiagnosticTests(unittest.TestCase):
    """Keep original failure evidence without changing exceptions or inventing browser crashes."""

    def test_all_sources_reach_stdout_and_run_logs_without_private_messages(self) -> None:
        """Use the real formatter and run-log handler for every deployed source."""

        for source in ["news", "threads", "facebook", "youtube", "tiktok"]:
            with self.subTest(source=source):
                logger = logging.getLogger('scraper.' + source)
                previous = logger.handlers[:], logger.level, logger.propagate
                stream, sink = io.StringIO(), MemoryRunLogSink()
                output = logging.StreamHandler(stream)
                output.setFormatter(JsonFormatter())
                run = RunLogHandler(sink, {"poll_id": "fixture-poll"}, batch_size=1)
                logger.handlers, logger.propagate = [output, run], False
                logger.setLevel(logging.INFO)
                try:
                    failure = ValueError('Authorization: private-sentinel <html>private-sentinel</html>')
                    with self.assertRaises(ValueError) as caught:
                        with failure_scope(source, 'parse', poll_id='fixture-poll', target_id='https://user:private-sentinel@example.test/rss?key=private-sentinel#private-sentinel'):
                            raise failure
                    self.assertIs(caught.exception, failure)
                    payload = json.loads(stream.getvalue())
                    entry = sink.read()[0]
                    self.assertEqual(payload['failure_diagnostic'], entry['fields']['failure_diagnostic'])
                    self.assertEqual(payload['target_id'], 'https://example.test/rss')
                    self.assertEqual(payload['poll_id'], 'fixture-poll')
                    self.assertEqual(payload['failure_diagnostic']['category'], 'parse')
                    self.assertGreaterEqual(payload['failure_diagnostic']['elapsed_seconds'], 0)
                    self.assertNotIn('private-sentinel', stream.getvalue())
                    self.assertNotIn('private-sentinel', json.dumps(sink.read(), default=str))
                    self.assertNotIn('browser', payload['failure_diagnostic'])
                finally:
                    run.close()
                    logger.handlers, level, logger.propagate = previous
                    logger.setLevel(level)

    def test_categories_keep_http_auth_timeout_network_session_and_closed_separate(self) -> None:
        """Classify normalized observations rather than treating BROWSER_FAILED as a crash."""

        cases = [(TimeoutError('private-sentinel'), 'BROWSER_FAILED', 'timeout'),
                 (URLError(TimeoutError('private-sentinel')), 'REQUEST_FAILED', 'timeout'),
                 (URLError('private-sentinel'), 'REQUEST_FAILED', 'network'),
                 (HTTPException('private-sentinel'), 'REQUEST_FAILED', 'network'),
                 (RuntimeError('BrowserType.launch_persistent_context: ProcessSingleton private-sentinel'), 'BROWSER_FAILED', 'session_in_use'),
                 (RuntimeError('Page.evaluate: Target page, context or browser has been closed private-sentinel'), 'BROWSER_FAILED', 'browser_closed'),
                 (RuntimeError('private-sentinel'), 'AUTH_REQUIRED', 'auth'),
                 (RuntimeError('private-sentinel'), 'CHALLENGE_REQUIRED', 'challenge'),
                 (HTTPError('https://x/?key=private-sentinel', 429, 'private-sentinel', {}, None), 'RATE_LIMITED', 'http')]
        for failure, code, category in cases:
            with self.subTest(category=category), self.assertLogs('scraper.threads', 'WARNING') as logs:
                log_failure(failure, source='threads', stage='launch', error_code=code, timeout_seconds=30)
            diagnostic = logs.records[0].failure_diagnostic
            self.assertEqual(diagnostic['category'], category)
            self.assertEqual(diagnostic['timeout_seconds'], 30)
            self.assertIsNone(diagnostic['browser']['page_closed'])
            self.assertNotIn('private-sentinel', JsonFormatter().format(logs.records[0]))
            if isinstance(failure, HTTPError):
                self.assertEqual(diagnostic['http_status'], 429)
                failure.close()

    def test_observation_errors_are_unknown_and_scope_context_is_restored(self) -> None:
        """Do not turn driver observation failures into false or leak a target to the next poll."""

        page = MagicMock()
        page.is_closed.side_effect = RuntimeError('private-sentinel')
        self.assertIsNone(browser_state(page)['page_closed'])
        with self.assertLogs('scraper.youtube', 'WARNING') as logs:
            with failure_scope('youtube', 'collection', poll_id='first', target_id='channel'):
                log_failure(ValueError('private-sentinel'), stage='parse')
            log_failure(ValueError('private-sentinel'), source='youtube', stage='parse')
        self.assertEqual(logs.records[0].poll_id, 'first')
        self.assertIsNone(logs.records[1].poll_id)
        self.assertIsNone(logs.records[1].target_id)

    def test_media_thread_inherits_poll_and_target_without_changing_failed_references(self) -> None:
        """Exercise the real archive pool and its unchanged failure outcome."""

        downloader = MagicMock()
        downloader.download.side_effect = MediaError('MEDIA_DOWNLOAD_FAILED')
        archive = MediaArchiver(MemoryStore(), downloader, MediaSettings(attempts=1))
        event = image_event()
        with self.assertLogs('scraper.facebook', 'WARNING') as logs:
            with failure_scope('facebook', 'collection', poll_id='media-poll', target_id='channel'):
                uploaded = archive.archive([event], time.monotonic() + 10)
        self.assertEqual(uploaded, 0)
        self.assertEqual(event['content']['media'][0]['status'], 'FAILED')
        self.assertEqual(logs.records[0].poll_id, 'media-poll')
        self.assertEqual(logs.records[0].target_id, 'channel')
        self.assertEqual(logs.records[0].failure_diagnostic['stage'], 'media')

    def test_message_allowlist_does_not_retain_fill_arguments_or_later_call_logs(self) -> None:
        """Preserve the API operation and timeout without credentials or HTML."""

        operation, message = safe_message(RuntimeError('Locator.fill: Timeout 30000ms exceeded. password=private-sentinel\nCall log: <html>private-sentinel</html>'))
        self.assertEqual((operation, message), ('Locator.fill', 'Timeout 30000ms exceeded'))
        self.assertIsNone(safe_target('http://[invalid'))

    def test_fractional_timeout_is_allowlisted_without_arbitrary_suffix(self) -> None:
        """Normalize fractional driver timeouts without retaining call logs or secrets."""

        error = RuntimeError('Locator.inner_text: Timeout 0.1251234567890123ms exceeded. private-sentinel')
        self.assertEqual(safe_message(error), ('Locator.inner_text', 'Timeout 0.1251234567890123ms exceeded'))
        self.assertEqual(safe_message(RuntimeError('Timeout 9999999999ms exceeded'))[1], 'Unrecognized message withheld')

    def test_thread_copy_preserves_existing_cooperative_control_boundaries(self) -> None:
        """Copy diagnostic correlation without exporting owner-only cancellation into workers."""

        control = PollControl()
        control.start()
        with control.bind(), failure_scope('news', 'collection', poll_id='fixture-poll'):
            context = copy_diagnostic_context()
            self.assertIsNone(context.run(current_control))
            with self.assertLogs('scraper.news', 'WARNING') as logs:
                context.run(log_failure, ValueError('private-sentinel'), stage='parse')
        self.assertEqual(logs.records[0].poll_id, 'fixture-poll')
