"""Verify typed environment parsing and safe validation of subtitle deployment settings."""

import os
import unittest
from unittest.mock import patch

from scraper_shared.transcripts.settings import TranscriptSettings


class SettingsTests(unittest.TestCase):
    """Keep per-source controls independent and fail on malformed deployment values."""

    def test_environment_overrides_every_shared_operational_control(self) -> None:
        """Parse booleans, limits, language, headers, domains and policy from source-prefixed env."""

        values = {
            'ENABLED': 'false', 'TIMEOUT_SECONDS': '45', 'LANGUAGE': 'en-US',
            'SOCKET_TIMEOUT_SECONDS': '4', 'DEADLINE_RESERVE_SECONDS': '0', 'FAILURE_THRESHOLD': '7',
            'MAX_PAGE_BYTES': '1000', 'MAX_CAPTION_BYTES': '2000', 'MAX_EVENT_BYTES': '3000',
            'MAX_SEGMENTS': '12', 'READ_CHUNK_BYTES': '256', 'USER_AGENT': 'FixtureAgent/2',
            'ACCEPT_LANGUAGE': 'en-US', 'ALLOWED_DOMAINS': 'youtube.com, googlevideo.com',
            'PREFER_MANUAL': 'false', 'PREFERRED_FORMAT': 'json3', 'WORKERS': '8',
        }
        with patch.dict(os.environ, {'YOUTUBE_TRANSCRIPT_' + key: value for key, value in values.items()}, clear=True):
            settings = TranscriptSettings.from_environment('youtube')
            tiktok = TranscriptSettings.from_environment('tiktok')
        self.assertEqual(settings, TranscriptSettings(
            enabled=False, timeout_seconds=45, language='en-US', socket_timeout_seconds=4,
            deadline_reserve_seconds=0, failure_threshold=7, max_page_bytes=1000,
            max_caption_bytes=2000, max_event_bytes=3000, max_segments=12, read_chunk_bytes=256,
            user_agent='FixtureAgent/2', accept_language='en-US',
            allowed_domains=('youtube.com', 'googlevideo.com'), prefer_manual=False, preferred_format='json3', workers=8,
        ))
        self.assertEqual(tiktok, TranscriptSettings())

    def test_invalid_values_fail_without_disclosing_the_value(self) -> None:
        """Reject malformed numbers, booleans, locale, headers and domain boundaries before IO."""

        invalid = [
            ('ENABLED', 'maybe'), ('PREFER_MANUAL', '1'), ('TIMEOUT_SECONDS', 'nan'),
            ('WORKERS', '0'), ('WORKERS', '17'), ('WORKERS', '2.5'),
            ('SOCKET_TIMEOUT_SECONDS', 'inf'), ('DEADLINE_RESERVE_SECONDS', '-1'),
            ('FAILURE_THRESHOLD', '1.5'), ('MAX_PAGE_BYTES', '0'), ('MAX_CAPTION_BYTES', '-1'),
            ('MAX_EVENT_BYTES', '0'), ('MAX_SEGMENTS', '0'), ('READ_CHUNK_BYTES', '0'),
            ('LANGUAGE', 'invalid language'), ('PREFERRED_FORMAT', 'bad format'),
            ('USER_AGENT', 'Agent\r\nInjected: private-value'), ('ACCEPT_LANGUAGE', ''),
            ('ALLOWED_DOMAINS', ''), ('ALLOWED_DOMAINS', '*.tiktok.com'),
            ('ALLOWED_DOMAINS', 'https://www.tiktok.com/private-value'),
            ('ALLOWED_DOMAINS', '127.0.0.1'), ('ALLOWED_DOMAINS', 'youtube.com,,tiktok.com'),
        ]
        for name, value in invalid:
            with self.subTest(name=name), patch.dict(os.environ, {'TIKTOK_TRANSCRIPT_' + name: value}, clear=True):
                with self.assertRaises(ValueError) as error:
                    TranscriptSettings.from_environment('tiktok')
                self.assertIn('TIKTOK_TRANSCRIPT_' + name, str(error.exception))
                self.assertNotIn('private-value', str(error.exception))

    def test_timeouts_can_exceed_old_fixed_ceiling(self) -> None:
        """Allow deployment budgets beyond 120 seconds while the caller still clips target/poll deadlines."""

        with patch.dict(os.environ, {'TIKTOK_TRANSCRIPT_TIMEOUT_SECONDS': '180'}, clear=True):
            self.assertEqual(TranscriptSettings.from_environment('tiktok').timeout_seconds, 180)
