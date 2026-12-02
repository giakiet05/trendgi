"""Verify page-state classification, launch options and environment configuration."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from facebook_scraper.browser import (
    PageSnapshot,
    PageState,
    classify,
    launch_options,
    raise_for_state,
)
from facebook_scraper.config import (
    ScraperSettings,
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
    normalize_page,
)
from facebook_scraper.errors import (
    AuthRequiredError,
    RateLimitedError,
    TargetUnavailableError,
)


def snap(url: str = "https://www.facebook.com/thanhnien", text: str = "", dialogs: tuple[bool, ...] = ()) -> PageSnapshot:
    """Build a page snapshot."""

    return PageSnapshot(url, text, dialogs)


class ClassifyTests(unittest.TestCase):
    """Classify what a logged-out visitor sees, most restrictive first."""

    def test_states(self) -> None:
        """Each observed screen maps to one state."""

        cases = [
            (snap(), PageState.OK),
            (snap(dialogs=(True,)), PageState.LOGIN_PROMPT),
            (snap(dialogs=(True, False)), PageState.WALLED),
            (snap(text="Trang này hiện không hiển thị. Tải lại trang"), PageState.THROTTLED),
            (snap(text="This page isn't available right now"), PageState.THROTTLED),
            (snap(text="Bạn hiện không xem được nội dung này"), PageState.UNAVAILABLE),
            (snap(url="https://www.facebook.com/checkpoint/123"), PageState.AUTH_REQUIRED),
            (snap(url="https://www.facebook.com/login/?next=x", text="Trang này hiện không hiển thị"), PageState.AUTH_REQUIRED),
        ]
        for value, expected in cases:
            with self.subTest(expected=expected, text=value.text, dialogs=value.dialogs):
                self.assertIs(classify(value), expected)

    def test_blocking_states_raise_stop_errors(self) -> None:
        """Throttle, login and unavailable screens raise; normal screens do not."""

        with self.assertRaises(AuthRequiredError):
            raise_for_state(PageState.AUTH_REQUIRED)
        with self.assertRaises(RateLimitedError) as caught:
            raise_for_state(PageState.THROTTLED)
        self.assertEqual(caught.exception.code, "FACEBOOK_THROTTLED")
        with self.assertRaises(TargetUnavailableError) as missing:
            raise_for_state(PageState.UNAVAILABLE)
        self.assertEqual(missing.exception.code, "CONTENT_UNAVAILABLE")
        for state in (PageState.OK, PageState.LOGIN_PROMPT, PageState.WALLED):
            raise_for_state(state)

    def test_launch_options_use_a_real_window_and_chrome(self) -> None:
        """Patchright guidance: no emulated viewport, real Chrome, matching locale/time zone."""

        options = launch_options(ScraperSettings(), 12)
        self.assertTrue(options["no_viewport"])
        self.assertEqual(options["channel"], "chrome")
        self.assertEqual((options["locale"], options["timezone_id"]), ("vi-VN", "Asia/Ho_Chi_Minh"))
        self.assertEqual(options["timeout"], 12000)
        self.assertFalse(options["headless"])
        self.assertNotIn("channel", launch_options(ScraperSettings(browser_channel=""), 1))


class ConfigTests(unittest.TestCase):
    """Validate environment and target files."""

    def test_defaults(self) -> None:
        """An empty environment yields the documented defaults."""

        with mock.patch.dict(os.environ, {}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.keyword_limit), (30, 20))
        self.assertEqual(settings.search_freshness, "d")
        self.assertFalse(settings.headless)
        self.assertEqual(settings.kafka_client_id, "facebook-scraper")
        self.assertFalse(settings.download_images)
        # Posts now carry image references, so the shared media switch enables archiving as for other sources.
        with mock.patch.dict(os.environ, {"MEDIA_ARCHIVE_ENABLED": "true"}, clear=True):
            self.assertTrue(load_settings().download_images)

    def test_overrides_and_invalid_values(self) -> None:
        """Numbers, booleans and enums are validated and named in errors without their values."""

        with mock.patch.dict(os.environ, {"FACEBOOK_SEED_LIMIT": "5", "FACEBOOK_SEARCH_FRESHNESS": "w", "FACEBOOK_HEADLESS": "true"}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.seed_limit, settings.search_freshness, settings.headless), (5, "w", True))
        for env, name in (({"FACEBOOK_SEED_LIMIT": "0"}, "FACEBOOK_SEED_LIMIT"),
                          ({"FACEBOOK_SEED_LIMIT": "nan"}, "FACEBOOK_SEED_LIMIT"),
                          ({"FACEBOOK_HEADLESS": "yes"}, "FACEBOOK_HEADLESS"),
                          ({"FACEBOOK_SEARCH_FRESHNESS": "y"}, "FACEBOOK_SEARCH_FRESHNESS"),
                          ({"FACEBOOK_BROWSER_CHANNEL": "firefox"}, "FACEBOOK_BROWSER_CHANNEL"),
                          ({"FACEBOOK_TIMEZONE_ID": "UTC; rm"}, "FACEBOOK_TIMEZONE_ID"),
                          ({"FACEBOOK_SEARCH_REGION": "vietnam"}, "FACEBOOK_SEARCH_REGION"),
                          ({"FACEBOOK_TARGET_DELAY_MIN_SECONDS": "30"}, "FACEBOOK_TARGET_DELAY_MIN_SECONDS")):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaisesRegex(ValueError, name):
                    load_settings()

    def test_page_names(self) -> None:
        """Page names are lowercase vanity names or numeric IDs, never URLs."""

        self.assertEqual(normalize_page(" @ThanhNien "), "thanhnien")
        self.assertEqual(normalize_page("kenh14.vn"), "kenh14.vn")
        self.assertEqual(normalize_page(" Groups/Hong_Bien-HN "), "groups/hong_bien-hn")
        for bad in ("https://facebook.com/x", "a/b", "x", "a b", "name?x=1", "groups/", "groups/1/posts"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_page(bad)

    def test_target_files(self) -> None:
        """Seeds must be nonempty; keywords may be empty; both reject non-string arrays."""

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "t.json"
            path.write_text(json.dumps(["ThanhNien", "thanhnien", "baotuoitre"]))
            self.assertEqual(load_seeds(path), {"thanhnien": "thanhnien", "baotuoitre": "baotuoitre"})
            path.write_text(json.dumps(["  giá   vàng "]))
            self.assertEqual(load_keywords(path), {"keyword:giá vàng": "giá vàng"})
            path.write_text("[]")
            self.assertEqual(load_keywords(path), {})
            with self.assertRaises(ValueError):
                load_seeds(path)
            path.write_text('{"a": 1}')
            with self.assertRaises(ValueError):
                load_keywords(path)
        with self.assertRaises(ValueError):
            keyword_target("   ")

    def test_committed_target_files_load(self) -> None:
        """The image's seed and keyword files are valid."""

        root = Path(__file__).parent.parent
        self.assertTrue(load_seeds(root / "seeds.json"))
        load_keywords(root / "keywords.json")


if __name__ == "__main__":
    unittest.main()
