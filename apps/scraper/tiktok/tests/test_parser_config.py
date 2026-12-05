"""Verify experiment-derived mapping and environment budgets without external access."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scraper_shared.validation import validate_raw_post
from tiktok_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
    normalize_username,
)
from tiktok_scraper.parser import observed_count, utc_now, video_event, video_reference


def sample_item(video_id: str = "7696488195638316308", username: str = "vtv24news") -> dict:
    """Return the shape used by the validated public-video experiment."""

    return {"id": video_id, "desc": "A test #topic", "createTime": "1791978307", "author": {"id": "123", "uniqueId": username, "nickname": "Fixture creator", "verified": True}, "authorStats": {"followerCount": 1000}, "video": {"duration": 39, "cover": "https://example.test/cover.jpg"}, "textExtra": [{"hashtagName": "topic"}], "stats": {"playCount": 1300000, "diggCount": 14200, "commentCount": 0, "shareCount": 17500, "collectCount": "1427"}}


def committed_config(name: str) -> Path:
    """Return a committed target file: next to the package in a checkout, under /app/config in the image."""

    local = Path(__file__).resolve().parents[1] / name
    return local if local.exists() else Path("/app/config") / name


class ParserTests(unittest.TestCase):
    """Keep original identities, null/zero semantics, and separate discovery labels."""

    def test_counts_do_not_guess_missing_or_abbreviated_values(self) -> None:
        """Preserve observed zero and reject booleans, negatives, and abbreviated counts."""

        self.assertEqual(observed_count(0), 0)
        self.assertEqual(observed_count("1427"), 1427)
        for value in (None, True, -1, "1.2K", "-3", 1.5, "١"):
            self.assertIsNone(observed_count(value))

    def test_event_reuses_experiment_mapping_and_validates_contract(self) -> None:
        """Map stable ID, real creation time, author attributes, and all observed metrics."""

        event = video_event(sample_item(), "vtv24news", 2, utc_now())
        validate_raw_post(event)
        self.assertEqual(event["published_at"], "2026-10-14T11:45:07Z")
        self.assertEqual(event["metrics"]["comments"], 0)
        self.assertEqual(event["metrics"]["saves"], 1427)
        self.assertEqual(event["author"]["external_id"], "123")
        self.assertEqual(event["author"]["followers"], 1000)
        self.assertEqual(event["content"]["tags"], ["topic"])
        self.assertEqual(event["source_specific"]["tiktok"]["result_rank"], 2)

    def test_unknown_fields_stay_null_instead_of_synthetic_defaults(self) -> None:
        """Do not invent publication time, counters, language, or profile attributes."""

        event = video_event({"id": "123", "textExtra": None}, "example", 1, utc_now())
        validate_raw_post(event)
        for value in (event["metrics"], event["published_at"], event["content"]["language"], event["author"]["followers"]):
            self.assertIsNone(value)
        event = video_event({"id": "123", "createTime": 10 ** 100}, "example", 1, utc_now())
        self.assertIsNone(event["published_at"])

    def test_search_labels_and_original_language_are_not_classification(self) -> None:
        """Retain foreign-language raw data while distinguishing search from seed discovery."""

        item = sample_item()
        item["textLanguage"] = "en"
        event = video_event(item, "vtv24news", 1, utc_now(), query="iphone duo")
        validate_raw_post(event)
        self.assertEqual(event["content"]["language"], "en")
        self.assertEqual(event["discovery"], {"method": "keyword_search", "scope": "expanded", "target": None, "query": "iphone duo"})
        self.assertEqual(event["source_specific"]["tiktok"]["discovery_surface"], "search_video_web")

    def test_video_id_and_requested_author_must_match(self) -> None:
        """Reject redirects or suggested creators instead of assigning false seed provenance."""

        for item in ({"id": "invalid"}, sample_item(username="another")):
            with self.assertRaises(ValueError):
                video_event(item, "vtv24news", 1, utc_now())

    def test_top_search_preserves_actual_discovery_surface(self) -> None:
        """Label Top video observations separately from Video-tab and profile results."""

        event = video_event(sample_item(), "vtv24news", 1, utc_now(), query="giá vàng", search_surface="top")
        validate_raw_post(event)
        self.assertEqual(event["content_type"], "video")
        self.assertEqual(event["source_specific"]["tiktok"]["discovery_surface"], "search_top_web")
        self.assertEqual(event["source_specific"]["tiktok"]["item_surface"], "search_general_full_api")
        with self.assertRaises(ValueError):
            video_event(sample_item(), "vtv24news", 1, utc_now(), query="giá vàng", search_surface="unknown")

    def test_urls_require_exact_https_origin_and_canonical_video_path(self) -> None:
        """Ignore unsafe anchors while preserving a query-bearing public video reference."""

        self.assertEqual(video_reference("https://www.tiktok.com/@First/video/123?lang=vi"), ("first", "123"))
        for url in ("https://tiktok.example/@first/video/123", "http://tiktok.com/@first/video/123", "https://user:pass@tiktok.com/@first/video/123", "https://tiktok.com:444/@first/video/123", "https://tiktok.com/@first/photo/123"):
            self.assertIsNone(video_reference(url))

    def test_repeat_snapshots_have_distinct_event_ids(self) -> None:
        """Keep video identity across polls but create a fresh observation identity."""

        first = video_event(sample_item(), "vtv24news", 1, utc_now())
        second = video_event(sample_item(), "vtv24news", 1, utc_now())
        self.assertEqual(first["external_id"], second["external_id"])
        self.assertNotEqual(first["event_id"], second["event_id"])


class ConfigTests(unittest.TestCase):
    """Validate independent seed/query controls and editable JSON without dotenv reads."""

    def test_defaults_and_environment_overrides(self) -> None:
        """Load conservative item ceilings and separate finite target timeouts."""

        with patch.dict(os.environ, {}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit, settings.max_age_hours), (100, 100, 168))
        self.assertFalse(settings.disable_gpu)
        self.assertEqual((settings.seed_timeout_seconds, settings.keyword_timeout_seconds, settings.poll_timeout_seconds), (180, 300, 3600))
        with patch.dict(os.environ, {"TIKTOK_SEED_LIMIT": "3", "TIKTOK_KEYWORD_LIMIT": "7", "TIKTOK_HEADLESS": "false", "TIKTOK_DISABLE_GPU": "true", "TIKTOK_CHALLENGE_WAIT_SECONDS": "90"}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (3, 7))
        self.assertFalse(settings.headless)
        self.assertTrue(settings.disable_gpu)
        self.assertEqual(settings.challenge_wait_seconds, 90)

    def test_keyword_search_surface_defaults_to_top_and_allows_video(self) -> None:
        """Keep the selected Top surface explicit and reject unsupported route labels."""

        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(load_settings().keyword_search_surface, "top")
        with patch.dict(os.environ, {"TIKTOK_KEYWORD_SEARCH_SURFACE": "video"}, clear=True):
            self.assertEqual(load_settings().keyword_search_surface, "video")
        with patch.dict(os.environ, {"TIKTOK_KEYWORD_SEARCH_SURFACE": "unknown"}, clear=True):
            with self.assertRaises(ValueError):
                load_settings()

    def test_browser_engine_channel_and_time_zone(self) -> None:
        """Default to Patchright with Chrome, allow the upstream driver, and reject free text."""

        with patch.dict(os.environ, {}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.browser_engine, settings.browser_channel, settings.timezone_id),
                         ("patchright", "chrome", "Asia/Ho_Chi_Minh"))
        with patch.dict(os.environ, {"TIKTOK_BROWSER_ENGINE": "Playwright", "TIKTOK_BROWSER_CHANNEL": "",
                                     "TIKTOK_TIMEZONE_ID": "Etc/GMT+7"}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.browser_engine, settings.browser_channel, settings.timezone_id),
                         ("playwright", "", "Etc/GMT+7"))
        for key, value in (("TIKTOK_BROWSER_ENGINE", "selenium"), ("TIKTOK_BROWSER_CHANNEL", "msedge"),
                           ("TIKTOK_TIMEZONE_ID", "UTC; rm"), ("TIKTOK_TIMEZONE_ID", "")):
            with self.subTest(key=key, value=value), patch.dict(os.environ, {key: value}, clear=True), self.assertRaises(ValueError):
                load_settings()

    def test_browsing_policy_defaults_and_invalid_ranges(self) -> None:
        """Validate source-local policy controls without extending backend runtime options."""

        with patch.dict(os.environ, {}, clear=True):
            settings = load_settings()
        # Crawl pacing and decoy browsing are off by default (scraper speed-up, 05/12/2026); tab recycling stays on.
        self.assertEqual((settings.pacing_enabled, settings.recycle_tabs, settings.browsing_enabled), (False, True, False))
        self.assertEqual((settings.batch_target_count, settings.batch_active_seconds, settings.empty_target_threshold), (5, 900, 3))
        for key, value in (("TIKTOK_PACING_ENABLED", "yes"), ("TIKTOK_RECYCLE_TABS", "1"),
                           ("TIKTOK_EMPTY_TARGET_THRESHOLD", "0"), ("TIKTOK_BATCH_ACTIVE_SECONDS", "nan"),
                           ("TIKTOK_BROWSING_ACTION_MIN", "4"), ("TIKTOK_RECOVERY_PAUSE_MIN_SECONDS", "999")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}, clear=True), self.assertRaises(ValueError):
                load_settings()

    def test_invalid_controls_fail_before_browser_launch(self) -> None:
        """Reject invalid limits, nonfinite timeouts, and unsupported boolean spellings."""

        for name, value in (("TIKTOK_SEED_LIMIT", "0"), ("TIKTOK_KEYWORD_LIMIT", "1.5"), ("TIKTOK_POLL_TIMEOUT_SECONDS", "nan"), ("TIKTOK_BROWSER_TIMEOUT_SECONDS", "inf"), ("TIKTOK_CHALLENGE_WAIT_SECONDS", "-1"), ("TIKTOK_MAX_SCROLLS", "-1"), ("TIKTOK_HEADLESS", "yes"), ("KAFKA_CLIENT_ID", "")):
            with self.subTest(name=name), patch.dict(os.environ, {name: value}, clear=True), self.assertRaises(ValueError):
                load_settings()

    def test_pacing_ranges_must_be_ordered(self) -> None:
        """Reject inverted delay and scroll ranges before browser launch."""

        for minimum, maximum in (
            ("TIKTOK_INITIAL_WAIT_MIN_SECONDS", "TIKTOK_INITIAL_WAIT_MAX_SECONDS"),
            ("TIKTOK_SCROLL_WAIT_MIN_SECONDS", "TIKTOK_SCROLL_WAIT_MAX_SECONDS"),
            ("TIKTOK_TARGET_DELAY_MIN_SECONDS", "TIKTOK_TARGET_DELAY_MAX_SECONDS"),
            ("TIKTOK_SCROLL_DELTA_MIN", "TIKTOK_SCROLL_DELTA_MAX"),
        ):
            with self.subTest(minimum=minimum), patch.dict(
                os.environ, {minimum: "10", maximum: "1"}, clear=True,
            ), self.assertRaises(ValueError):
                load_settings()

    def test_render_workaround_requires_an_explicit_boolean(self) -> None:
        """Reject invalid GPU toggles instead of silently changing browser rendering."""

        with patch.dict(os.environ, {"TIKTOK_DISABLE_GPU": "yes"}, clear=True), self.assertRaises(ValueError):
            load_settings()

    def test_seed_and_keyword_files_validate_exact_targets(self) -> None:
        """Keep experiment handles and allow empty keyword configuration without guessing seeds."""

        seeds = load_seeds(committed_config("seeds.json"))
        self.assertEqual(len(seeds), 10)
        self.assertTrue({"vtv24news", "linhbarbie", "vekechuyen", "sammy.becool"}.issubset(seeds))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text('["@VTV24NEWS", "vtv24news"]')
            self.assertEqual(load_seeds(path), {"vtv24news": "vtv24news"})
            path.write_text("[]")
            self.assertEqual(load_keywords(path), {})
            with self.assertRaises(ValueError):
                load_seeds(path)
            path.write_text('["  iphone   duo "]')
            self.assertEqual(load_keywords(path), {"keyword:iphone duo": "iphone duo"})
            for text in ("null", "[42]", "not-json"):
                path.write_text(text)
                with self.assertRaises(ValueError):
                    load_keywords(path)

    def test_unsafe_handles_and_empty_keywords_are_rejected(self) -> None:
        """Reject paths or URLs where only an exact handle/query identifier is allowed."""

        self.assertEqual(normalize_username(" @VTV24NEWS "), "vtv24news")
        for value in ("https://tiktok.com/@example", "../example", "a", "a" * 25):
            with self.assertRaises(ValueError):
                normalize_username(value)
        with self.assertRaises(ValueError):
            keyword_target("  ")
