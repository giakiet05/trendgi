"""Test strict, immutable collection flags without a browser or storage connection."""

import logging
import os
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.api.enrichment import (
    collection_defaults,
    poll_transcripts,
    validate_image_storage,
)
from scraper_shared.media import archive_from_environment
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.transcripts.settings import TranscriptSettings
from trend_contracts import Source


class CollectionOptionTests(unittest.TestCase):
    """Protect inheritance, explicit false, storage readiness and fresh per-poll transcript state."""

    def test_startup_defaults_are_source_specific_and_strict(self) -> None:
        """Read existing env flags without adding transcript capability to Threads."""

        with patch.dict(os.environ, {'MEDIA_ARCHIVE_ENABLED': 'false', 'YOUTUBE_TRANSCRIPT_ENABLED': 'false'}, clear=True):
            self.assertEqual(collection_defaults(Source.YOUTUBE), {'download_images': False, 'fetch_transcript': False, 'fetch_comments': False})
            self.assertEqual(collection_defaults(Source.THREADS), {'download_images': False})
        with patch.dict(os.environ, {'MEDIA_ARCHIVE_ENABLED': 'invalid'}, clear=True), self.assertRaises(ValueError):
            collection_defaults(Source.TIKTOK)

    def test_disabled_transcript_never_constructs_or_fetches(self) -> None:
        """Off must skip optional work rather than requesting a transcript and dropping it later."""

        factory = MagicMock()
        self.assertIsNone(poll_transcripts(factory, enabled=False))
        factory.assert_not_called()

    def test_enabling_overrides_default_without_mutating_next_poll(self) -> None:
        """Turn an environment-disabled factory on for one command while preserving its startup policy."""

        settings = replace(TranscriptSettings(), enabled=False)
        factory = lambda: TranscriptEnricher(MagicMock(), MagicMock(), settings, logging.getLogger('test.collection'))
        first = poll_transcripts(factory, enabled=True)
        self.assertTrue(first.settings.enabled)
        self.assertFalse(settings.enabled)
        inherited = poll_transcripts(factory, enabled=None)
        self.assertFalse(inherited.settings.enabled)
        self.assertIsNot(first, inherited)

    def test_image_enable_requires_storage_but_off_does_not(self) -> None:
        """Reject unavailable storage before a requested image-enabled command reaches the queue."""

        for enabled in (False, True):
            command = PollCommand(command_id=str(uuid7()), targets=[{'kind': 'KEYWORD', 'query': 'fixture'}],
                                  options={'download_images': enabled})
            if enabled:
                with self.assertRaises(ValueError):
                    validate_image_storage(command, None)
            else:
                validate_image_storage(command, None)
            validate_image_storage(command, MagicMock())

    def test_configured_storage_can_be_enabled_when_default_is_off(self) -> None:
        """Prepare a lazy storage adapter without network or credentials when only the bucket is configured."""

        with patch.dict(os.environ, {'MEDIA_ARCHIVE_ENABLED': 'false', 'MEDIA_S3_BUCKET': 'fixture'}, clear=True):
            self.assertIsNone(archive_from_environment())
            self.assertIsNotNone(archive_from_environment(configured=True))
        with patch.dict(os.environ, {'MEDIA_ARCHIVE_ENABLED': 'false'}, clear=True):
            self.assertIsNone(archive_from_environment(configured=True))
