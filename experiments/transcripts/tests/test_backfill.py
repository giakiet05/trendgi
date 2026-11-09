"""Verify lossless, resumable JSONL enrichment without source requests or Kafka access."""

import hashlib
import json
import logging
import time
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock

from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.transcripts.models import Track, TranscriptError, TranscriptSettings
from backfill_pipeline import run_backfill, scan_inputs
from backfill_store import output_lock

VTT = 'WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng giảm\n'


def event(source: str = 'youtube', identity: int = 1, observation: int = 1) -> dict:
    """Return a complete synthetic raw event with stable video identity and distinct observation IDs."""

    return {
        'schema_version': 2, 'event_id': f'{source}-{identity}-{observation}', 'source': source,
        'external_id': f'{identity:011d}', 'content_type': 'article' if source == 'news' else 'post' if source == 'threads' else 'video',
        'url': f'https://example.vn/items/{identity}', 'published_at': None, 'collected_at': '2026-11-01T00:00:00Z',
        'content': {'title': 'Original title', 'text': 'Original caption', 'tags': None, 'language': None,
                    'thumbnail_url': None, 'duration_seconds': None, 'media': None, 'media_completeness': 'UNKNOWN'},
        'author': {'external_id': 'channel', 'username': None, 'display_name': None, 'followers': None, 'verified': None},
        'metrics': None, 'discovery': {'method': 'target_account', 'scope': 'seed', 'target': 'channel', 'query': None},
        'source_specific': {},
    }


def enricher(payloads=None) -> TranscriptEnricher:
    """Return real enrichment policy with fake track discovery and bounded-text IO."""

    provider, client = MagicMock(), MagicMock()
    provider.tracks.return_value = [Track('https://www.youtube.com/subtitle', 'vi', True, 'fixture', 'webvtt')]
    client.fetch.return_value = VTT
    if payloads is not None:
        client.fetch.side_effect = payloads
    return TranscriptEnricher(provider, client, TranscriptSettings(), logging.getLogger('test.backfill'))


class BackfillTests(unittest.TestCase):
    """Protect inputs/order, deduplicate requests and persist progress across interrupted invocations."""

    def setUp(self) -> None:
        """Create isolated input/output paths with no live platform dependencies."""

        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.input = self.root / 'raw-posts.jsonl'
        self.output = self.root / 'derived'
        self.scopes = {'youtube': 'test-v1', 'tiktok': 'test-v1'}

    def tearDown(self) -> None:
        """Release only files created by the test's TemporaryDirectory."""

        self.temporary.cleanup()

    def write(self, rows: list[dict]) -> bytes:
        """Write a frozen fixture and return its exact bytes for preservation assertions."""

        raw = ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows).encode()
        self.input.write_bytes(raw)
        return raw

    def read(self) -> list[dict]:
        """Read the final derived JSONL fixture after atomic finalization."""

        return [json.loads(line) for line in (self.output / self.input.name).read_bytes().splitlines()]

    def run_job(self, clients=None, **kwargs) -> dict:
        """Invoke a real pipeline with fresh per-source enrichment state and no pacing delays."""

        return run_backfill([self.input], self.output,
            clients or {'youtube': enricher(), 'tiktok': enricher()}, self.scopes, delay=0, **kwargs)

    def test_scan_is_read_only_and_counts_unique_videos(self) -> None:
        """Count duplicate observations once without creating cache/output or source requests."""

        raw = self.write([event(), event(observation=2), event('tiktok'), event('news')])
        result = scan_inputs([self.input], set(self.scopes))
        self.assertEqual((result['rows'], result['unique_videos']), (4, 2))
        self.assertEqual(result['files'][0]['sha256'], hashlib.sha256(raw).hexdigest())
        self.assertFalse(self.output.exists())
        self.assertEqual(self.input.read_bytes(), raw)

    def test_preserves_all_rows_order_metadata_and_nonvideo_bytes(self) -> None:
        """Deduplicate video requests while copying every observation and leaving other sources untouched."""

        rows = [event(), event(observation=2), event('tiktok'), event('news'), event('threads')]
        raw = self.write(rows)
        clients = {'youtube': enricher(), 'tiktok': enricher()}
        result = self.run_job(clients)
        derived = self.read()
        self.assertEqual((result['status'], result['rows'], result['attempted_this_run']), ('COMPLETE', 5, 2))
        self.assertEqual([row['event_id'] for row in derived], [row['event_id'] for row in rows])
        for before, after in zip(rows, derived, strict=True):
            transcript = after['content'].pop('transcript', None)
            self.assertEqual(after, before)
            if before['source'] in self.scopes:
                self.assertEqual(transcript['text'], 'Giá vàng giảm')
                self.assertNotIn('segments', transcript)
        self.assertEqual(self.input.read_bytes(), raw)
        for client in clients.values():
            self.assertEqual(client.client.fetch.call_count, 1)

    def test_resume_after_interrupt_reuses_committed_unique_results(self) -> None:
        """Persist the first result before interruption and request only the missing identity on resume."""

        self.write([event(), event(identity=2)])
        first = enricher([VTT, KeyboardInterrupt()])
        with self.assertRaises(KeyboardInterrupt):
            self.run_job({'youtube': first, 'tiktok': enricher()})
        self.assertFalse((self.output / self.input.name).exists())
        second = enricher()
        result = self.run_job({'youtube': second, 'tiktok': enricher()}, resume=True)
        self.assertEqual((result['status'], result['attempted_this_run']), ('COMPLETE', 1))
        self.assertEqual(second.client.fetch.call_count, 1)
        cached = enricher()
        self.run_job({'youtube': cached, 'tiktok': enricher()}, resume=True, max_videos=0)
        cached.client.fetch.assert_not_called()

    def test_challenge_stops_one_source_but_preserves_other_source_and_pending_rows(self) -> None:
        """Retain the challenge outcome and every raw row without repeatedly requesting a blocked source."""

        self.write([event('tiktok'), event('tiktok', 2), event('tiktok', 3), event()])
        tiktok, youtube = enricher([TranscriptError('CHALLENGE')]), enricher()
        released = MagicMock()
        result = self.run_job({'tiktok': tiktok, 'youtube': youtube}, on_source_stopped=released)
        self.assertEqual((result['status'], result['rows'], result['pending_unique'], result['failed_unique']), ('PARTIAL', 4, 2, 1))
        self.assertEqual(tiktok.client.fetch.call_count, 1)
        self.assertEqual(result['stopped_sources']['tiktok'], 'CIRCUIT_OPEN_CHALLENGE')
        self.assertEqual(self.read()[-1]['content']['transcript']['status'], 'SUCCESS')
        released.assert_called_once_with('tiktok')

    def test_failed_results_retry_only_when_explicitly_requested(self) -> None:
        """Resume skips persisted failures by default; retry-failed refreshes them once per unique identity."""

        self.write([event(), event(observation=2)])
        self.run_job({'youtube': enricher([TranscriptError('NETWORK_ERROR')]), 'tiktok': enricher()})
        client = enricher()
        self.assertEqual(self.run_job({'youtube': client, 'tiktok': enricher()}, resume=True)['attempted_this_run'], 0)
        client.client.fetch.assert_not_called()
        client = enricher()
        result = self.run_job({'youtube': client, 'tiktok': enricher()}, resume=True, retry_failed=True)
        self.assertEqual((result['status'], client.client.fetch.call_count), ('COMPLETE', 1))

    def test_existing_success_on_later_duplicate_avoids_fetch_and_removes_legacy_cues(self) -> None:
        """Reuse a previously captured transcript regardless of input order, preserving its observation time."""

        first, second = event(), event(observation=2)
        client = enricher()
        client.enrich(second, {}, time.monotonic()+30)
        transcript = second['content']['transcript']
        transcript['segments'] = [{'text': 'Giá vàng giảm', 'start': 0, 'duration': 1}]
        self.write([first, second])
        clients = {'youtube': enricher(), 'tiktok': enricher()}
        self.assertEqual(self.run_job(clients)['attempted_this_run'], 0)
        clients['youtube'].client.fetch.assert_not_called()
        for row in self.read():
            self.assertNotIn('segments', row['content']['transcript'])
            self.assertEqual(row['content']['transcript']['observed_at'], transcript['observed_at'])

    def test_limits_do_not_truncate_dataset(self) -> None:
        """Limit subtitle work only, keeping the full dataset and truthful pending counts."""

        self.write([event(), event(identity=2), event('news')])
        result = self.run_job(max_videos=1)
        self.assertEqual((result['rows'], result['attempted_this_run'], result['pending_unique']), (3, 1, 1))
        self.assertEqual(len(self.read()), 3)

    def test_overwrite_changed_input_and_concurrent_output_are_rejected(self) -> None:
        """Protect source paths and refuse mismatched resume or simultaneous jobs on the same directory."""

        self.write([event()])
        with self.assertRaises(ValueError):
            run_backfill([self.input], self.root, {}, {})
        self.run_job(max_videos=0)
        self.write([event(identity=2)])
        with self.assertRaises(ValueError):
            self.run_job(resume=True)
        with output_lock(self.output):
            with self.assertRaises(ValueError):
                self.run_job(resume=True)

    def test_input_mutation_during_fetch_cannot_finalize_output(self) -> None:
        """Check the original hash again when materializing, rather than silently mixing dataset snapshots."""

        self.write([event()])
        client = enricher()

        def changed(*args, **kwargs):
            """Simulate an external writer changing input after preflight validation."""

            row = event()
            row['content']['text'] = 'Changed externally'
            self.write([row])
            return VTT

        client.client.fetch.side_effect = changed
        with self.assertRaises(ValueError):
            self.run_job({'youtube': client, 'tiktok': enricher()})
        self.assertFalse((self.output / self.input.name).exists())
