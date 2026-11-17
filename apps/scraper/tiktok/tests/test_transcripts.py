"""Verify TikTok track discovery and streamed optional enrichment without browser navigation."""

import json
import logging
import os
import time
import unittest
from unittest.mock import MagicMock, patch

from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.transcripts.models import TranscriptError, TranscriptSettings
from test_parser_config import sample_item
from tiktok_scraper.collector import collect_keyword, collect_profile
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.responses import TikTokItemCapture
from tiktok_scraper.transcripts import (
    TikTokTracks,
    item_tracks,
    transcript_factory_from_environment,
)


def item_with_tracks() -> dict:
    """Return an observed response item advertising a Vietnamese WebVTT track."""

    item = sample_item("123", "vtv24news")
    item["video"]["subtitleInfos"] = [{"Url": "https://www.tiktok.com/caption?signature=private", "LanguageCodeName": "vie-VN", "Format": "webvtt"}]
    return item


class TikTokTranscriptTests(unittest.TestCase):
    """Reuse captured subtitle metadata and preserve base observations when enrichment fails."""

    def test_configured_fallback_policy_is_frozen_at_startup(self) -> None:
        """Disable extra detail requests without losing captured tracks or poll-state isolation."""

        with patch.dict(os.environ, {'TIKTOK_TRANSCRIPT_DETAIL_FALLBACK_ENABLED': 'false',
                                     'TIKTOK_TRANSCRIPT_LANGUAGE': 'en'}, clear=True):
            factory = transcript_factory_from_environment()
        enricher, client = factory(), MagicMock()
        self.assertEqual(enricher.settings.language, 'en')
        self.assertIsNot(enricher, factory())
        self.assertEqual(len(enricher.provider.tracks({'external_id': '123'}, item_with_tracks(), client, 0)), 1)
        with self.assertRaises(TranscriptError):
            enricher.provider.tracks({'external_id': '123'}, {}, client, 0)
        client.fetch.assert_not_called()

    def test_captured_tracks_skip_detail_page(self) -> None:
        """Avoid an extra HTML request whenever current search/profile metadata has subtitleInfos."""

        client = MagicMock()
        tracks = TikTokTracks().tracks({"external_id": "123"}, item_with_tracks(), client, time.monotonic() + 10)
        self.assertEqual(tracks[0].language, "vie-VN")
        self.assertIsNone(tracks[0].is_generated)
        client.fetch.assert_not_called()

    def test_public_detail_fallback(self) -> None:
        """Read exact public detail JSON without moving the scraper's active page."""

        client = MagicMock()
        data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"statusCode": 0, "itemInfo": {"itemStruct": item_with_tracks()}}}}
        client.fetch.return_value = '<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__">' + json.dumps(data) + '</script>'
        tracks = TikTokTracks().tracks({"external_id": "123", "url": "https://www.tiktok.com/@vtv24news/video/123"}, {}, client, time.monotonic() + 10)
        self.assertEqual(len(tracks), 1)
        self.assertEqual(client.fetch.call_count, 1)

    def test_absent_metadata_is_not_observed_empty_list(self) -> None:
        """Keep missing fields inconclusive; only an explicitly observed empty array means no tracks observed."""

        item = item_with_tracks()
        item["video"]["subtitleInfos"] = []
        self.assertEqual(item_tracks(item, "123"), [])
        del item["video"]["subtitleInfos"]
        with self.assertRaises(TranscriptError) as error:
            item_tracks(item, "123")
        self.assertEqual(error.exception.code, "METADATA_UNAVAILABLE")
        with self.assertRaises(TranscriptError) as error:
            item_tracks(item_with_tracks(), "456")
        self.assertEqual(error.exception.code, "VIDEO_ID_MISMATCH")

    def test_challenge_is_not_caption_absence(self) -> None:
        """Do not attempt to solve public-page challenges or misclassify them as missing subtitles."""

        client = MagicMock()
        client.fetch.return_value = '<script id="cs"></script>'
        with self.assertRaises(TranscriptError) as error:
            TikTokTracks().tracks({"external_id": "123", "url": "https://www.tiktok.com/@vtv24news/video/123"}, {}, client, time.monotonic() + 10)
        self.assertEqual(error.exception.code, "CHALLENGE")

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links")
    def test_seed_and_keyword_stream_enriched_items(self, discovery, capture_type) -> None:
        """Enrich once before publishing streamed references; do not repeat enrichment in final iteration."""

        for seed in (True, False):
            page, client = MagicMock(), MagicMock()
            capture = TikTokItemCapture("/expected")
            capture.items = {"123": item_with_tracks()}
            capture_type.return_value = capture
            references = [("vtv24news", "123")]

            def discover(*args, **kwargs):
                """Deliver references during discovery, as real browser responses do."""

                kwargs["on_references"](references)
                return references

            discovery.side_effect = discover
            client.fetch.return_value = "WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng giảm\n"
            enricher = TranscriptEnricher(TikTokTracks(), client, TranscriptSettings(), logging.getLogger("test.tiktok"))
            observed = []
            collector, target = (collect_profile, "vtv24news") if seed else (collect_keyword, "giá vàng")
            events = collector(page, target, ScraperSettings(max_age_hours=0), transcripts=enricher,
                               on_event=lambda event, deadline: observed.append(event))
            self.assertEqual(events, observed)
            self.assertEqual(events[0]["content"]["transcript"]["text"], "Giá vàng giảm")
            self.assertNotIn("segments", events[0]["content"]["transcript"])
            self.assertEqual(client.fetch.call_count, 1)
            page.goto.assert_not_called()

    @patch("tiktok_scraper.collector.TikTokItemCapture")
    @patch("tiktok_scraper.collector.discover_links", return_value=[("vtv24news", "123")])
    def test_optional_failure_keeps_base_item(self, discovery, capture_type) -> None:
        """Keep profile/search metadata publishable after an optional transcript timeout."""

        capture = TikTokItemCapture("/expected")
        capture.items = {"123": item_with_tracks()}
        capture_type.return_value = capture
        client = MagicMock()
        client.fetch.side_effect = TranscriptError("TIMEOUT")
        enricher = TranscriptEnricher(TikTokTracks(), client, TranscriptSettings(), logging.getLogger("test.tiktok"))
        records = collect_profile(MagicMock(), "vtv24news", ScraperSettings(max_age_hours=0), transcripts=enricher)
        self.assertEqual(records[0]["content"]["transcript"]["error_code"], "TIMEOUT")
        self.assertNotIn("segments", records[0]["content"]["transcript"])
        self.assertEqual(records[0]["content"]["text"], "A test #topic")


class TranscriptStartupTests(unittest.IsolatedAsyncioTestCase):
    """Ensure invalid subtitle env cannot start the browser or Kafka producer."""

    async def test_invalid_config_fails_before_browser_and_kafka(self) -> None:
        """Fail on malformed language at startup without opening external resources."""

        from tiktok_scraper.api.app import _lifespan, app

        with patch.dict(os.environ, {'TIKTOK_TRANSCRIPT_LANGUAGE': 'invalid language'}), \
             patch('tiktok_scraper.api.app.KafkaPublisher') as publisher, \
             patch('tiktok_scraper.api.app.TikTokScraperService') as service:
            with self.assertRaises(ValueError):
                async with _lifespan(app):
                    self.fail('Invalid configuration must not start the API')
            publisher.assert_not_called()
            service.assert_not_called()
