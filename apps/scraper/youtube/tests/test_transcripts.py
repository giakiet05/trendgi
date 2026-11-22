"""Test public YouTube caption metadata and enrichment during normal collection."""

import json
import logging
import os
import time
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.commands import PollCommand
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.transcripts.models import TranscriptError, TranscriptSettings
from test_collector import channel_page, id_page
from test_config_parser import CHANNEL, sample_video
from test_service import FakePublisher
from youtube_scraper.collector import collect_keyword, collect_seed
from youtube_scraper.config import ScraperSettings
from youtube_scraper.service import YouTubeScraperService
from youtube_scraper.transcripts import (
    YouTubeTracks,
    player_tracks,
    transcript_factory_from_environment,
)


def player(identity: str = "00000000001") -> dict:
    """Return exact player metadata with an automatic and a manual Vietnamese track."""

    return {"videoDetails": {"videoId": identity}, "playabilityStatus": {"status": "OK"},
            "captions": {"playerCaptionsTracklistRenderer": {"captionTracks": [
                {"baseUrl": "https://www.youtube.com/automatic", "languageCode": "vi", "kind": "asr", "vssId": "a.vi"},
                {"baseUrl": "https://www.youtube.com/manual", "languageCode": "vi", "vssId": ".vi"}]}}}


class YouTubeTranscriptTests(unittest.TestCase):
    """Keep Data API discovery and optional public-caption access independent."""

    def test_command_collection_flags_control_real_poll_dependencies(self) -> None:
        """Toggle optional IO in consecutive commands without leaking settings into the next poll."""

        api, archiver, provider, http = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        api.with_timeout.return_value = api
        archiver.archive.return_value = 0
        provider.tracks.return_value = []
        factory = MagicMock(side_effect=lambda: TranscriptEnricher(provider, http, TranscriptSettings(enabled=False), logging.getLogger('test.flags')))
        service = YouTubeScraperService(ScraperSettings(seed_limit=1, delay_seconds=0), {}, api,
                                       FakePublisher(), logging.getLogger('test.flags'), archiver=archiver,
                                       transcript_factory=factory)
        for enabled in (False, True, False):
            api.get.side_effect = [channel_page(), id_page([1]), {'items': [sample_video()]}]
            command = PollCommand(command_id=str(uuid7()), targets=[{'kind': 'SEED', 'target_key': CHANNEL, 'display_name': 'Fixture'}],
                                  options={'download_images': enabled, 'fetch_transcript': enabled})
            self.assertEqual(service.run_poll(command=command).items_published, 1)
        self.assertEqual(factory.call_count, 1)
        self.assertEqual(provider.tracks.call_count, 1)
        self.assertEqual(archiver.archive.call_count, 1)
        self.assertFalse(service._settings.download_images)

    def test_configured_player_client_endpoints_and_provenance(self) -> None:
        """Apply startup client/URL overrides and name the actual metadata surface in the event."""

        with patch.dict(os.environ, {
            'YOUTUBE_TRANSCRIPT_CLIENT_NAME': 'WEB', 'YOUTUBE_TRANSCRIPT_CLIENT_VERSION': '2.0',
            'YOUTUBE_TRANSCRIPT_WATCH_URL': 'https://www.youtube.com/custom-watch',
            'YOUTUBE_TRANSCRIPT_PLAYER_URL': 'https://www.youtube.com/custom-player',
        }, clear=True):
            factory = transcript_factory_from_environment()
        enricher = factory()
        client = MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"public-metadata"', json.dumps(player()),
                                   'WEBVTT\n\n00:00.000 --> 00:01.000\nText\n']
        enricher.client = client
        event = {'source': 'youtube', 'external_id': '00000000001', 'content': {}}
        enricher.enrich(event, {}, time.monotonic()+60)
        self.assertEqual(client.fetch.call_args_list[0].args[0], 'https://www.youtube.com/custom-watch?v=00000000001')
        self.assertEqual(client.fetch.call_args_list[1].args[0], 'https://www.youtube.com/custom-player?key=public-metadata')
        self.assertEqual(client.fetch.call_args_list[1].kwargs['post_body']['context']['client'],
                         {'clientName': 'WEB', 'clientVersion': '2.0'})
        self.assertEqual(event['content']['transcript']['provenance'], 'youtube_player_web_caption_tracks')
        self.assertIsNot(enricher, factory())
        self.assertEqual(factory().provider.client_version, '2.0')

    def test_invalid_client_and_endpoint_configuration_is_rejected(self) -> None:
        """Reject endpoint credentials, foreign domains and malformed client identities at startup."""

        for name, value in (
            ('CLIENT_NAME', 'bad client'), ('CLIENT_VERSION', ''),
            ('WATCH_URL', 'http://www.youtube.com/watch'),
            ('PLAYER_URL', 'https://user:secret@www.youtube.com/player'),
            ('PLAYER_URL', 'https://www.youtube.com/player?key=private'),
            ('WATCH_URL', 'https://example.test/watch'),
        ):
            with self.subTest(name=name), patch.dict(os.environ, {'YOUTUBE_TRANSCRIPT_' + name: value}, clear=True):
                with self.assertRaises(ValueError):
                    transcript_factory_from_environment()

    def test_public_player_provenance_and_manual_preference(self) -> None:
        """Use the page-advertised client key, exact video identity and manual Vietnamese text."""

        client = MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"public-metadata"', json.dumps(player()),
                                   "WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng\n"]
        event = {"source": "youtube", "external_id": "00000000001", "content": {}}
        enricher = TranscriptEnricher(YouTubeTracks(), client, TranscriptSettings(), logging.getLogger("test.youtube"))
        enricher.enrich(event, {}, time.monotonic() + 60)
        result = event["content"]["transcript"]
        self.assertEqual((result["status"], result["is_generated"]), ("SUCCESS", False))
        self.assertNotIn("segments", result)
        self.assertEqual(result["provenance"], "youtube_player_android_caption_tracks")
        self.assertEqual(client.fetch.call_args_list[1].kwargs["post_body"]["videoId"], "00000000001")
        self.assertEqual(client.fetch.call_args_list[2].args[0], "https://www.youtube.com/manual")

    def test_login_bot_and_mismatch_are_not_no_captions(self) -> None:
        """Retain access failures and identity errors as explicit inconclusive outcomes."""

        for status, reason, code in (("LOGIN_REQUIRED", "Sign in", "VIDEO_LOGIN_REQUIRED"),
                                     ("LOGIN_REQUIRED", "This video is private", "VIDEO_PRIVATE"),
                                     ("LOGIN_REQUIRED", "Confirm you are not a bot", "CHALLENGE")):
            data = player()
            data["playabilityStatus"] = {"status": status, "reason": reason}
            with self.assertRaises(TranscriptError) as error:
                player_tracks(data, "00000000001")
            self.assertEqual(error.exception.code, code)
        with self.assertRaises(TranscriptError) as error:
            player_tracks(player("anotherid01"), "00000000001")
        self.assertEqual(error.exception.code, "VIDEO_ID_MISMATCH")

    def test_bad_player_metadata_is_safe_failure(self) -> None:
        """Handle malformed/empty metadata without leaking raw bodies or request URLs."""

        client = MagicMock()
        for payload in ("", "[]", '{"videoDetails":null}'):
            client.fetch.side_effect = ['"INNERTUBE_API_KEY":"public-metadata"', payload]
            with self.assertRaises(TranscriptError):
                YouTubeTracks().tracks({"external_id": "00000000001"}, {}, client, time.monotonic() + 10)

    def test_seed_and_keyword_emit_enriched_items_before_callback(self) -> None:
        """Exercise both collector paths and preserve every original field on optional timeout."""

        for seed in (True, False):
            api, provider, captions = MagicMock(), MagicMock(), MagicMock()
            api.get.side_effect = ([channel_page()] if seed else []) + [id_page([1], search=not seed), {"items": [sample_video()]}]
            provider.tracks.side_effect = TranscriptError("TIMEOUT")
            enricher = TranscriptEnricher(provider, captions, TranscriptSettings(), logging.getLogger("test.youtube"))
            observed = []
            collector, target = (collect_seed, CHANNEL) if seed else (collect_keyword, "giá vàng")
            events = collector(api, target, ScraperSettings(seed_limit=1, keyword_limit=1),
                               transcripts=enricher, on_event=lambda event, deadline: observed.append(event))
            self.assertEqual(events, observed)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["content"]["transcript"]["error_code"], "TIMEOUT")
            self.assertNotIn("segments", events[0]["content"]["transcript"])
            self.assertEqual(events[0]["metrics"]["views"], 0)

    def test_service_publishes_failed_transcript_and_recreates_poll_state(self) -> None:
        """Confirm base items reach the publisher and a later poll gets a new circuit breaker."""

        publisher, api, provider, captions = FakePublisher(), MagicMock(), MagicMock(), MagicMock()
        provider.tracks.side_effect = TranscriptError("CHALLENGE")
        factory = MagicMock(side_effect=lambda: TranscriptEnricher(provider, captions, TranscriptSettings(), logging.getLogger("test.youtube")))
        service = YouTubeScraperService(ScraperSettings(seed_limit=1, delay_seconds=0), {CHANNEL: {}}, api,
                                        publisher, logging.getLogger("test.youtube"), transcript_factory=factory)
        for _ in range(2):
            api.get.side_effect = [channel_page(), id_page([1]), {"items": [sample_video()]}]
            self.assertEqual(service.run_poll().items_published, 1)
        self.assertEqual((factory.call_count, provider.tracks.call_count, len(publisher.raw)), (2, 2, 2))
        self.assertTrue(all(event["content"]["transcript"]["status"] == "FAILED" for event in publisher.raw))


class InnertubeKeyCacheTests(unittest.TestCase):
    """Scrape the shared public player key once and recover when it rotates."""

    CAPTION = "WEBVTT\n\n00:00.000 --> 00:01.000\nText\n"

    def test_watch_page_is_fetched_once_across_videos_and_polls(self) -> None:
        """Later videos, even in a new poll's enricher, reuse the cached key."""

        provider, client = YouTubeTracks(), MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"k1"', json.dumps(player("00000000001")), self.CAPTION,
                                    json.dumps(player("00000000002")), self.CAPTION]
        for identity in ("00000000001", "00000000002"):
            event = {"source": "youtube", "external_id": identity, "content": {}}
            TranscriptEnricher(provider, client, TranscriptSettings(), logging.getLogger("test.key")).enrich(event, {}, time.monotonic() + 60)
            self.assertEqual(event["content"]["transcript"]["status"], "SUCCESS")
        urls = [call.args[0] for call in client.fetch.call_args_list]
        self.assertEqual(sum("watch?" in url for url in urls), 1)
        self.assertTrue(urls[3].endswith("player?key=k1"))

    def test_stale_cached_key_is_refetched_once(self) -> None:
        """A player error with a cached key refreshes the key and retries the same video."""

        provider, client = YouTubeTracks(), MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"old"', json.dumps(player("00000000001")),
                                    TranscriptError("HTTP_ERROR"), '"INNERTUBE_API_KEY":"new"', json.dumps(player("00000000002"))]
        provider.tracks({"external_id": "00000000001"}, {}, client, time.monotonic() + 10)
        tracks = provider.tracks({"external_id": "00000000002"}, {}, client, time.monotonic() + 10)
        self.assertEqual(len(tracks), 2)
        self.assertTrue(client.fetch.call_args_list[4].args[0].endswith("player?key=new"))

    def test_fresh_key_failure_is_not_retried(self) -> None:
        """A key fetched for this very call is not refetched; the error is the item outcome."""

        provider, client = YouTubeTracks(), MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"k1"', TranscriptError("ACCESS_DENIED")]
        with self.assertRaises(TranscriptError) as error:
            provider.tracks({"external_id": "00000000001"}, {}, client, time.monotonic() + 10)
        self.assertEqual((error.exception.code, client.fetch.call_count), ("ACCESS_DENIED", 2))

    def test_non_key_failure_with_cached_key_is_not_retried(self) -> None:
        """Only key-shaped failures trigger a refetch; timeouts surface unchanged."""

        provider, client = YouTubeTracks(), MagicMock()
        client.fetch.side_effect = ['"INNERTUBE_API_KEY":"k1"', json.dumps(player()), TranscriptError("TIMEOUT")]
        provider.tracks({"external_id": "00000000001"}, {}, client, time.monotonic() + 10)
        with self.assertRaises(TranscriptError) as error:
            provider.tracks({"external_id": "00000000001"}, {}, client, time.monotonic() + 10)
        self.assertEqual((error.exception.code, client.fetch.call_count), ("TIMEOUT", 3))

    def test_cache_is_not_environment_configuration(self) -> None:
        """The runtime cache field is skipped by environment parsing."""

        with patch.dict(os.environ, {"YOUTUBE_TRANSCRIPT_KEY_CACHE": "x"}, clear=True):
            factory = transcript_factory_from_environment()
        self.assertIsNone(factory().provider.key_cache._key)


class BatchEnrichmentTests(unittest.TestCase):
    """Enrich each Data API batch at once and keep callback order."""

    def test_collector_enriches_whole_batch_once_before_callbacks(self) -> None:
        """One enrich_many call per batch; callbacks follow API order with transcripts attached."""

        api, transcripts = MagicMock(), MagicMock()
        api.get.side_effect = [channel_page(), id_page([1, 2, 3]), {"items": [sample_video(i) for i in (1, 2, 3)]}]

        def enrich_many(items, _deadline) -> None:
            """Mark every event as enriched in place."""

            for event, _ in items:
                event["content"]["transcript"] = {"status": "SKIPPED"}

        transcripts.enrich_many.side_effect = enrich_many
        observed = []
        collect_seed(api, CHANNEL, ScraperSettings(seed_limit=3), transcripts=transcripts,
                     on_event=lambda event, _deadline: observed.append(event))
        self.assertEqual(transcripts.enrich_many.call_count, 1)
        self.assertEqual([event["external_id"] for event in observed], [f"{i:011d}" for i in (1, 2, 3)])
        self.assertTrue(all("transcript" in event["content"] for event in observed))


class TranscriptStartupTests(unittest.IsolatedAsyncioTestCase):
    """Ensure invalid transcript deployment settings fail before network-backed dependencies."""

    async def test_invalid_config_fails_before_kafka(self) -> None:
        """Validate env during API startup rather than after accepting a crawl command."""

        from youtube_scraper.api.app import _lifespan, app

        with patch.dict(os.environ, {'YOUTUBE_TRANSCRIPT_FAILURE_THRESHOLD': '0'}), \
             patch('youtube_scraper.api.app.KafkaPublisher') as publisher:
            with self.assertRaises(ValueError):
                async with _lifespan(app):
                    self.fail('Invalid configuration must not start the API')
            publisher.assert_not_called()
