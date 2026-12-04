"""Check HTTP and XML failures across real News worker threads without network calls."""

import logging
import unittest
from urllib.error import HTTPError

from news_scraper.collector import collect_publisher
from news_scraper.config import PublisherSeed
from scraper_shared.diagnostics import failure_scope
from scraper_shared.logging import JsonFormatter


class NewsDiagnosticTests(unittest.TestCase):
    """Keep feed failure outcomes and safely correlate their original causes."""

    def test_http_and_parse_failures_keep_poll_target_and_existing_failure_counts(self) -> None:
        """Workers retain poll context and never pass a malformed feed to publication."""

        seed = PublisherSeed(name='example', publisher_id='example.test', publisher_name='Example')
        for bad_xml in [False, True]:
            with self.subTest(bad_xml=bad_xml):
                delivered = []

                def fetch(*args):
                    """Return malformed XML or a bounded HTTP failure with private URL details."""
                    if bad_xml:
                        return b'<rss><private-sentinel>'
                    raise HTTPError('https://example.test/feed?key=private-sentinel', 503, 'private-sentinel', {}, None)

                with self.assertLogs('scraper.news', 'WARNING') as logs:
                    with failure_scope('news', 'collection', poll_id='news-poll', target_id='example'):
                        result = collect_publisher(seed, ['https://example.test/feed?key=private-sentinel'], 10, 30, 1,
                                                   logging.getLogger('scraper.news'), 'news-poll', fetch, on_feed=delivered.append)
                self.assertEqual((result.feeds_collected, result.feed_failures), (0, 1))
                self.assertEqual(delivered, [])
                diagnostics = [r for r in logs.records if hasattr(r, 'failure_diagnostic')]
                original = next(r for r in diagnostics if r.failure_diagnostic['stage'] == ('parse' if bad_xml else 'navigation'))
                self.assertEqual(original.poll_id, 'news-poll')
                self.assertEqual(original.target_id, 'example.test')
                self.assertNotIn('browser', original.failure_diagnostic)
                if not bad_xml:
                    self.assertEqual(original.failure_diagnostic['http_status'], 503)
                self.assertNotIn('private-sentinel', '\n'.join(JsonFormatter().format(r) for r in logs.records))
