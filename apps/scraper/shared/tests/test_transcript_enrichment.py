"""Verify optional enrichment, Kafka serialization and poll-local access protection."""

import json
import logging
import os
import time
import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import MagicMock, patch

from scraper_shared.kafka import KafkaConfig, KafkaPublisher
from scraper_shared.transcripts.enrichment import TranscriptEnricher
from scraper_shared.transcripts.models import Track, TranscriptError, TranscriptSettings
from scraper_shared.validation import validate_raw_post
from test_shared import FakeProducer, raw_event


def video() -> dict:
    """Return a valid video fixture retaining original caption and null metrics."""

    event = raw_event()
    event.update(source="tiktok", content_type="video", external_id="123", url="https://www.tiktok.com/@test/video/123")
    return event


class EnrichmentTests(unittest.TestCase):
    """Distinguish absence, failure and skipped work without discarding raw observations."""

    def setUp(self) -> None:
        """Inject track discovery and text IO into a fresh per-poll enricher."""

        self.provider, self.client = MagicMock(), MagicMock()
        self.provider.tracks.return_value = [Track("https://www.tiktok.com/sub?signature=private", "vie-VN", None, "tiktok_web_subtitle_infos", "webvtt")]
        self.client.fetch.return_value = "WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng\n\n00:01.000 --> 00:02.000\nGiá vàng\n"
        self.enricher = TranscriptEnricher(self.provider, self.client, TranscriptSettings(), logging.getLogger("test.transcripts"))
        self.deadline = time.monotonic() + 60

    def test_success_retains_original_and_publishes_text_without_cues(self) -> None:
        """Persist combined text/provenance without duplicated cues, timings or signed URLs."""

        event = video()
        original = deepcopy(event)
        self.enricher.enrich(event, {}, self.deadline)
        result = event["content"]["transcript"]
        self.assertEqual((result["status"], result["text"]), ("SUCCESS", "Giá vàng"))
        self.assertNotIn("segments", result)
        self.assertIsNone(result["is_generated"])
        for field in ("text", "title"):
            self.assertEqual(event["content"][field], original["content"][field])
        producer = FakeProducer()
        publisher = KafkaPublisher(KafkaConfig("unused", "test"), producer)
        self.assertEqual(publisher.publish_raw_posts([event]), 1)
        decoded = json.loads(producer.records[0][2])
        self.assertEqual(decoded["content"]["transcript"], result)
        self.assertTrue({"segments", "start", "duration"}.isdisjoint(decoded["content"]["transcript"]))
        self.assertNotIn("signature", json.dumps(decoded))

    def test_absence_and_language_do_not_fetch_track(self) -> None:
        """Report only observed track availability and never translate foreign tracks."""

        for tracks, status in (([], "NO_TRACKS_OBSERVED"), ([Track("unused", "en", True, "player")], "LANGUAGE_UNAVAILABLE")):
            self.provider.tracks.return_value = tracks
            event = video()
            event["external_id"] = status
            self.enricher.enrich(event, {}, self.deadline)
            validate_raw_post(event)
            self.assertEqual(event["content"]["transcript"]["status"], status)
        self.client.fetch.assert_not_called()

    def test_access_failure_opens_circuit_but_base_items_survive(self) -> None:
        """Stop optional network work for the poll after denial/challenge/login/rate limiting."""

        for code in ("ACCESS_DENIED", "RATE_LIMITED", "LOGIN_REQUIRED", "CHALLENGE"):
            with self.subTest(code=code):
                self.setUp()
                self.provider.tracks.side_effect = TranscriptError(code)
                first, second = video(), video()
                second["external_id"] = "456"
                for event in (first, second):
                    self.enricher.enrich(event, {}, self.deadline)
                    validate_raw_post(event)
                self.assertEqual(first["content"]["transcript"]["error_code"], code)
                self.assertEqual(second["content"]["transcript"]["status"], "SKIPPED")
                self.assertEqual(self.provider.tracks.call_count, 1)

    def test_three_failures_stop_only_optional_work(self) -> None:
        """Bound repeated metadata/network errors without aborting discovery."""

        self.provider.tracks.side_effect = TranscriptError("NETWORK_ERROR")
        for index in range(4):
            event = video()
            event["external_id"] = str(index)
            self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(self.provider.tracks.call_count, 3)
        self.assertEqual(event["content"]["transcript"]["status"], "SKIPPED")

    def test_item_playability_failures_do_not_stop_following_videos(self) -> None:
        """Skip restricted/unavailable videos without assuming their whole source requires login."""

        for code in ("VIDEO_UNAVAILABLE", "VIDEO_PRIVATE"):
            with self.subTest(code=code):
                self.setUp()
                self.provider.tracks.side_effect = [TranscriptError(code) for _ in range(4)] + [self.provider.tracks.return_value]
                for index in range(5):
                    event = video()
                    event["external_id"] = str(index)
                    self.enricher.enrich(event, {}, self.deadline)
                self.assertEqual(self.provider.tracks.call_count, 5)
                self.assertEqual(event["content"]["transcript"]["status"], "SUCCESS")

    def test_ambiguous_player_login_continues_once_but_repeated_failures_are_bounded(self) -> None:
        """Keep isolated player login local while stopping repeated inconclusive authentication failures."""

        self.provider.tracks.side_effect = [TranscriptError('VIDEO_LOGIN_REQUIRED'), self.provider.tracks.return_value]
        for index in range(2):
            event = video()
            event['external_id'] = str(index)
            self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(event['content']['transcript']['status'], 'SUCCESS')
        self.setUp()
        self.provider.tracks.side_effect = TranscriptError('VIDEO_LOGIN_REQUIRED')
        for index in range(4):
            event = video()
            event['external_id'] = str(index)
            self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(self.provider.tracks.call_count, 3)
        self.assertEqual(event['content']['transcript']['error_code'], 'CIRCUIT_OPEN_VIDEO_LOGIN_REQUIRED')

    def test_payload_limits_do_not_block_following_video_transcripts(self) -> None:
        """Keep oversize responses/cue lists/events local while retaining raw data and processing later videos."""

        for code in ('RESOURCE_TOO_LARGE', 'EVENT_TOO_LARGE', 'TOO_MANY_SEGMENTS'):
            with self.subTest(code=code):
                self.setUp()
                self.client.fetch.side_effect = [TranscriptError(code) for _ in range(4)] + [self.client.fetch.return_value]
                for index in range(5):
                    event = video()
                    event['external_id'] = str(index)
                    self.enricher.enrich(event, {}, self.deadline)
                    validate_raw_post(event)
                    if index < 4:
                        self.assertEqual(event['content']['transcript']['error_code'], code)
                        self.assertIsNone(event['content']['transcript']['text'])
                self.assertEqual(self.client.fetch.call_count, 5)
                self.assertEqual(event['content']['transcript']['status'], 'SUCCESS')

    def test_empty_subtitles_is_failure_not_absence(self) -> None:
        """Do not count empty HTTP-200 bodies as successfully downloaded text."""

        self.client.fetch.return_value = ""
        event = video()
        self.enricher.enrich(event, {}, self.deadline)
        validate_raw_post(event)
        self.assertEqual(event["content"]["transcript"]["error_code"], "EMPTY_SUBTITLES")
        self.assertNotIn("segments", event["content"]["transcript"])

    def test_legacy_transcript_cues_remain_readable(self) -> None:
        """Read old Kafka observations containing cues while new producers omit them."""

        event = video()
        self.enricher.enrich(event, {}, self.deadline)
        event["content"]["transcript"]["segments"] = [
            {"text": "Giá vàng", "start": 0.0, "duration": 1.0},
        ]
        validate_raw_post(event)

    def test_deadline_disabled_and_duplicate_skip_network(self) -> None:
        """Keep metadata publishable when optional work is disabled, repeated or out of budget."""

        event = video()
        self.enricher.enrich(event, {}, self.deadline)
        self.enricher.enrich(event, {}, self.deadline)
        duplicate = video()
        self.enricher.enrich(duplicate, {}, self.deadline)
        self.assertEqual(duplicate["content"]["transcript"]["error_code"], "DUPLICATE_OBSERVATION")
        self.assertEqual(self.provider.tracks.call_count, 1)
        for settings, deadline, code in ((TranscriptSettings(False), self.deadline, "DISABLED"),
                                          (TranscriptSettings(), 0, "BUDGET_EXHAUSTED")):
            enricher = TranscriptEnricher(self.provider, self.client, settings, logging.getLogger("test.transcripts"))
            event = video()
            enricher.enrich(event, {}, deadline)
            self.assertEqual(event["content"]["transcript"]["error_code"], code)

    def test_oversize_transcript_is_reported_without_truncation(self) -> None:
        """Avoid Kafka message rejection while keeping the original item and truthful failure."""

        event = video()
        self.enricher.settings = replace(self.enricher.settings, max_event_bytes=10)
        self.enricher.enrich(event, {}, self.deadline)
        validate_raw_post(event)
        self.assertEqual(event["content"]["transcript"]["error_code"], "EVENT_TOO_LARGE")
        self.assertIsNone(event["content"]["transcript"]["text"])

    def test_validation_rejects_invalid_cues_and_unexpected_url_fields(self) -> None:
        """Reject malformed contract extensions while older events without transcript stay valid."""

        event = video()
        validate_raw_post(event)
        self.enricher.enrich(event, {}, self.deadline)
        for change in ({"status": "UNKNOWN"}, {"url": "https://secret.test"}, {"is_generated": 1},
                       {"observed_at": "yesterday"}, {"error_code": "private?url"},
                       {"segments": [{"text": "Text", "start": float("nan"), "duration": 1}]}):
            invalid = deepcopy(event)
            invalid["content"]["transcript"].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_raw_post(invalid)

    def test_environment_flags_validate_before_io(self) -> None:
        """Expose independent enable/timeout controls without a new dependency or secret file."""

        with patch.dict(os.environ, {"YOUTUBE_TRANSCRIPT_ENABLED": "false", "YOUTUBE_TRANSCRIPT_TIMEOUT_SECONDS": "5"}, clear=True):
            self.assertEqual(TranscriptSettings.from_environment("youtube"), TranscriptSettings(False, 5))
        for key, value in (("ENABLED", "maybe"), ("TIMEOUT_SECONDS", "nan"), ("TIMEOUT_SECONDS", "0")):
            with patch.dict(os.environ, {"TIKTOK_TRANSCRIPT_" + key: value}, clear=True), self.assertRaises(ValueError):
                TranscriptSettings.from_environment("tiktok")

    def test_configured_language_failure_threshold_and_parser_limit(self) -> None:
        """Use deployment policy for track selection, failure suppression and transient cue bounds."""

        self.enricher.settings = replace(self.enricher.settings, language="en", failure_threshold=1)
        self.enricher.enrich(video(), {}, self.deadline)
        self.client.fetch.assert_not_called()
        self.enricher.settings = replace(self.enricher.settings, language="vi")
        self.provider.tracks.side_effect = TranscriptError("NETWORK_ERROR")
        event = video()
        event['external_id'] = '456'
        self.enricher.enrich(event, {}, self.deadline)
        event = video()
        event['external_id'] = '789'
        self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(event['content']['transcript']['error_code'], 'CIRCUIT_OPEN_NETWORK_ERROR')
        self.setUp()
        self.enricher.settings = replace(self.enricher.settings, max_segments=1)
        event = video()
        self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(event['content']['transcript']['error_code'], 'TOO_MANY_SEGMENTS')

    def test_configured_deadline_reserve_skips_before_source_request(self) -> None:
        """Honor a deployment's publication reserve independently of the subtitle timeout."""

        self.enricher.settings = replace(self.enricher.settings, deadline_reserve_seconds=120)
        event = video()
        self.enricher.enrich(event, {}, self.deadline)
        self.assertEqual(event['content']['transcript']['error_code'], 'BUDGET_EXHAUSTED')
        self.provider.tracks.assert_not_called()

    def test_manual_and_format_preferences_are_configurable(self) -> None:
        """Select tracks using configured policy rather than a permanently fixed manual/VTT order."""

        self.provider.tracks.return_value = [
            Track('https://www.youtube.com/automatic', 'vi', True, 'player', 'webvtt'),
            Track('https://www.youtube.com/manual', 'vi', False, 'player', 'json3'),
        ]
        for prefer_manual, preferred_format, expected in (
            (True, 'webvtt', 'manual'), (False, 'webvtt', 'automatic'), (False, 'json3', 'manual'),
        ):
            enricher = TranscriptEnricher(self.provider, self.client,
                replace(TranscriptSettings(), prefer_manual=prefer_manual, preferred_format=preferred_format),
                logging.getLogger('test.transcripts'))
            enricher.enrich(video(), {}, self.deadline)
            self.assertEqual(self.client.fetch.call_args.args[0], 'https://www.youtube.com/' + expected)


class ConcurrentEnrichmentTests(unittest.TestCase):
    """Run batch enrichment on worker threads without corrupting poll-local state."""

    def events(self, count: int) -> list[tuple[dict, dict]]:
        """Return `count` distinct video events paired with empty metadata."""

        items = []
        for index in range(count):
            event = video()
            event["external_id"] = str(1000 + index)
            items.append((event, {}))
        return items

    def enricher(self, provider: MagicMock, workers: int) -> TranscriptEnricher:
        """Build an enricher whose caption fetch always returns one Vietnamese cue."""

        client = MagicMock()
        client.fetch.return_value = "WEBVTT\n\n00:00.000 --> 00:01.000\nGiá vàng\n"
        return TranscriptEnricher(provider, client, TranscriptSettings(workers=workers), logging.getLogger("test.concurrent"))

    def test_batch_items_are_fetched_concurrently(self) -> None:
        """A barrier sized to the worker count only releases when all fetches overlap."""

        import threading

        barrier = threading.Barrier(4, timeout=5)
        provider = MagicMock()
        track = Track("https://www.tiktok.com/sub", "vi", None, "fixture", "webvtt")

        def tracks(*_args) -> list[Track]:
            """Block until four item fetches are in flight at once."""

            barrier.wait()
            return [track]

        provider.tracks.side_effect = tracks
        items = self.events(4)
        self.enricher(provider, workers=4).enrich_many(items, time.monotonic() + 60)
        self.assertEqual([event["content"]["transcript"]["status"] for event, _ in items], ["SUCCESS"] * 4)

    def test_single_worker_is_sequential_and_circuit_stops_later_items(self) -> None:
        """With one worker a challenge on the first item skips the rest, as before batching."""

        provider = MagicMock()
        provider.tracks.side_effect = TranscriptError("CHALLENGE")
        items = self.events(3)
        self.enricher(provider, workers=1).enrich_many(items, time.monotonic() + 60)
        codes = [event["content"]["transcript"]["error_code"] for event, _ in items]
        self.assertEqual(codes, ["CHALLENGE", "CIRCUIT_OPEN_CHALLENGE", "CIRCUIT_OPEN_CHALLENGE"])
        self.assertEqual(provider.tracks.call_count, 1)

    def test_concurrent_failures_still_open_circuit_and_every_item_gets_outcome(self) -> None:
        """Threads share the breaker: no item is left without a transcript outcome."""

        provider = MagicMock()
        provider.tracks.side_effect = TranscriptError("RATE_LIMITED")
        items = self.events(20)
        enricher = self.enricher(provider, workers=4)
        enricher.enrich_many(items, time.monotonic() + 60)
        self.assertEqual(enricher._stopped, "RATE_LIMITED")
        self.assertTrue(all(event["content"]["transcript"]["status"] == "FAILED" or
                            event["content"]["transcript"]["error_code"] == "CIRCUIT_OPEN_RATE_LIMITED"
                            for event, _ in items))
        self.assertLess(provider.tracks.call_count, 20)

    def test_duplicate_ids_in_one_batch_are_fetched_once(self) -> None:
        """Deduplication holds across threads: one fetch, one DUPLICATE_OBSERVATION."""

        provider = MagicMock()
        provider.tracks.return_value = []
        first, second = video(), video()
        self.enricher(provider, workers=4).enrich_many([(first, {}), (second, {})], time.monotonic() + 60)
        outcomes = sorted(event["content"]["transcript"]["error_code"] or event["content"]["transcript"]["status"]
                          for event in (first, second))
        self.assertEqual(outcomes, ["DUPLICATE_OBSERVATION", "NO_TRACKS_OBSERVED"])
        self.assertEqual(provider.tracks.call_count, 1)

    def test_programming_errors_propagate(self) -> None:
        """Only TranscriptError is an item outcome; other exceptions surface to the caller."""

        provider = MagicMock()
        provider.tracks.side_effect = RuntimeError("bug")
        with self.assertRaises(RuntimeError):
            self.enricher(provider, workers=4).enrich_many(self.events(3), time.monotonic() + 60)
