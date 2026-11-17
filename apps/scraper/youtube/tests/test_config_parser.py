"""Check experiment-derived video mapping and environment-controlled YouTube budgets."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scraper_shared.validation import validate_raw_post
from youtube_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
)
from youtube_scraper.parser import duration_seconds, optional_int, utc_now, video_event

CHANNEL = "UCabsTV34JwALXKGMqHpvUiA"


def sample_video(index: int = 1, channel: str = CHANNEL) -> dict:
    """Return a deterministic video shaped like the successful seed experiment response."""

    return {
        "id": f"{index:011d}",
        "snippet": {"channelId": channel, "channelTitle": "Fixture channel", "title": "Fixture video", "publishedAt": "2026-10-19T01:00:00Z"},
        "contentDetails": {"duration": "PT40S"}, "statistics": {"viewCount": "0"},
    }


def committed_config(name: str) -> Path:
    """Return a committed target file: next to the package in a checkout, under /app/config in the image."""

    local = Path(__file__).resolve().parents[1] / name
    return local if local.exists() else Path("/app/config") / name


class ConfigParserTests(unittest.TestCase):
    """Preserve source values, safe credentials, and separate seed/search controls."""

    def test_defaults_and_environment_overrides(self) -> None:
        """Load independent caps/timeouts and keep the configured key out of repr."""

        with patch.dict(os.environ, {}, clear=True):
            defaults = load_settings()
        self.assertEqual((defaults.seed_limit, defaults.keyword_limit, defaults.max_age_hours), (100, 100, 168))
        self.assertEqual((defaults.seed_timeout_seconds, defaults.keyword_timeout_seconds, defaults.poll_timeout_seconds), (180, 300, 3600))
        with patch.dict(os.environ, {
            "YOUTUBE_API_KEY": "private-test-key", "YOUTUBE_SEED_LIMIT": "3", "YOUTUBE_KEYWORD_LIMIT": "7",
            "YOUTUBE_SEED_TIMEOUT_SECONDS": "2", "YOUTUBE_KEYWORD_TIMEOUT_SECONDS": "4", "YOUTUBE_POLL_TIMEOUT_SECONDS": "10",
            "YOUTUBE_REQUEST_TIMEOUT_SECONDS": "1", "YOUTUBE_SEARCH_ORDER": "viewCount",
        }, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (3, 7))
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (2, 4, 10))
        self.assertEqual(settings.search_order, "viewCount")
        self.assertNotIn("private-test-key", repr(settings))

    def test_invalid_configuration_fails_before_network_access(self) -> None:
        """Reject zero/fractional limits, unbounded timeouts, and malformed search controls."""

        for name, value in [
            ("YOUTUBE_SEED_LIMIT", "0"), ("YOUTUBE_KEYWORD_LIMIT", "1.2"),
            ("YOUTUBE_SEED_TIMEOUT_SECONDS", "nan"), ("YOUTUBE_KEYWORD_TIMEOUT_SECONDS", "-1"),
            ("YOUTUBE_POLL_TIMEOUT_SECONDS", "inf"), ("YOUTUBE_REQUEST_TIMEOUT_SECONDS", "0"),
            ("YOUTUBE_DELAY_SECONDS", "-1"), ("YOUTUBE_SEARCH_ORDER", "invalid"),
            ("YOUTUBE_SEARCH_REGION", "Vietnam"), ("YOUTUBE_SEARCH_LANGUAGE", "invalid language"),
            ("KAFKA_BOOTSTRAP_SERVERS", ""),
        ]:
            with self.subTest(name=name), patch.dict(os.environ, {name: value}, clear=True):
                with self.assertRaises(ValueError):
                    load_settings()

    def test_seed_configuration_retains_experiment_and_verified_creators(self) -> None:
        """Retain experiment seeds, diversified creators, and unique exact channel IDs."""

        seed_path = committed_config("seeds.json")
        seeds = load_seeds(seed_path)
        original = {CHANNEL, "UC47WI-kZXFf0H_f7pvaNCEQ", "UCORwVnph7TK6rmyKozkV8_g", "UCyQobySFx_h9oFwsBV0KGdg", "UCOEucCL9r4YfNZ9Es6G-g9Q"}
        self.assertLess(original, set(seeds))
        raw_seeds = json.loads(seed_path.read_text(encoding="utf-8"))
        self.assertEqual(len(seeds), len(raw_seeds))
        self.assertEqual(seeds[CHANNEL]["name"], "VTV24")
        self.assertEqual(seeds["UCTMwsQCcKm06tdYCYflYOBw"]["name"], "ACN")
        self.assertTrue({"commentary", "lifestyle", "education"}.issubset({seed["group"] for seed in seeds.values()}))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "seeds.json"
            for raw in ([], ["not-an-object"], [{"channel_id": "https://youtube.com/@example"}], [{"channel_id": CHANNEL, "name": 42}]):
                path.write_text(json.dumps(raw), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_seeds(path)

    def test_optional_keywords_are_normalized_and_validated(self) -> None:
        """Allow no configured queries while rejecting malformed keyword configuration."""

        with TemporaryDirectory() as directory:
            path = Path(directory) / "keywords.json"
            path.write_text("[]", encoding="utf-8")
            self.assertEqual(load_keywords(path), {})
            path.write_text(json.dumps(["  topic   test ", "topic test"]), encoding="utf-8")
            self.assertEqual(load_keywords(path), {"keyword:topic test": "topic test"})
            for raw in ('[""]', '[42]', '{}', 'not-json'):
                path.write_text(raw, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_keywords(path)
        with self.assertRaises(ValueError):
            keyword_target("x" * 201)

    def test_duration_and_metric_parsing_preserve_null_and_zero(self) -> None:
        """Retain experiment duration/counter semantics without fabricating unavailable values."""

        self.assertEqual(duration_seconds("PT1H2M3S"), 3723)
        self.assertEqual(duration_seconds("P1DT2M"), 86520)
        self.assertEqual(duration_seconds("PT0S"), 0)
        for value in (None, "unknown", "P", "PT"):
            self.assertIsNone(duration_seconds(value))
        self.assertEqual(optional_int({"count": "0"}, "count"), 0)
        self.assertIsNone(optional_int({}, "count"))
        for value in (-1, True, "-1", "bad", 1.5):
            with self.assertRaises(ValueError):
                optional_int({"count": value}, "count")

    def test_seed_mapping_matches_contract_and_preserves_snapshots(self) -> None:
        """Keep stable video identity but create a distinct UUIDv7 observation on each call."""

        first = video_event(sample_video(), CHANNEL, utc_now())
        second = video_event(sample_video(), CHANNEL, utc_now())
        validate_raw_post(first)
        self.assertEqual(first["metrics"]["views"], 0)
        self.assertIsNone(first["metrics"]["likes"])
        self.assertEqual(first["content"]["duration_seconds"], 40)
        self.assertEqual(first["discovery"]["method"], "target_account")
        self.assertEqual(first["external_id"], second["external_id"])
        self.assertNotEqual(first["event_id"], second["event_id"])

    def test_keyword_mapping_uses_actual_author_and_no_empty_metric_snapshot(self) -> None:
        """Mark expansion without assigning seed-author attributes to search results."""

        video = sample_video(channel="outside-channel")
        video["statistics"] = {}
        video["snippet"]["publishedAt"] = "unknown"
        event = video_event(video, None, utc_now(), query="topic test")
        validate_raw_post(event)
        self.assertIsNone(event["metrics"])
        self.assertIsNone(event["published_at"])
        self.assertEqual(event["author"]["external_id"], "outside-channel")
        self.assertEqual(event["discovery"], {"method": "keyword_search", "scope": "expanded", "target": None, "query": "topic test"})
