"""Recreate the observed empty-search page in an offline Chromium fixture."""

import html
import json
import logging
from dataclasses import replace
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import quote

from playwright.sync_api import sync_playwright

from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.collector import collect_keyword
from tiktok_scraper.browsing import browse_between_targets
from tiktok_scraper.discovery import discover_links, page_has_empty_results
from tiktok_scraper.errors import AccessDeniedError, TargetUnavailableError
from tiktok_scraper.timeouts import Deadline
from test_parser_config import sample_item


def fixture_html(query: str, *, hidden: bool = False, caption: bool = False) -> str:
    """Return a controlled semantic fixture based on the screenshot, not TikTok's real DOM."""

    tag = "article" if caption else "section"
    style = ' style="display:none"' if hidden else ""
    return f'''<html><head><meta charset="utf-8"></head><body><aside><button>Đăng nhập</button></aside><main>
    <{tag}{style}><h2>Không tìm thấy kết quả dành cho &quot;{html.escape(query)}&quot;</h2>
    <p>Kiểm tra chính tả hoặc thử một tìm kiếm khác.</p></{tag}></main></body></html>'''


class EmptyResultsBrowserTests(unittest.TestCase):
    """Exercise real DOM visibility, route state and early stopping without TikTok traffic."""

    @classmethod
    def setUpClass(cls) -> None:
        """Launch one isolated headless Chromium for all controlled fixtures."""

        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls) -> None:
        """Close only the fixture browser and its Playwright owner."""

        cls.browser.close()
        cls.playwright.stop()

    def setUp(self) -> None:
        """Create a fresh context for each fixture and intercept all network requests."""

        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.query = "phòng gym california"
        self.document = fixture_html(self.query)
        self.page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=self.document))
        self.url = "https://www.tiktok.com/search/video?q=" + quote(self.query)
        self.page.goto(self.url)
        self.settings = ScraperSettings(pacing_enabled=False, initial_wait_min_seconds=0,
            initial_wait_max_seconds=0, empty_confirm_seconds=0.01, max_scrolls=0)

    def test_screenshot_message_is_detected_and_stops_without_scroll(self) -> None:
        """Confirm the same query twice, ignore sidebar login and stop discovery early."""

        self.assertTrue(page_has_empty_results(self.page, self.query, 1))
        with patch.object(self.page.mouse, "wheel") as wheel:
            with self.assertRaises(TargetUnavailableError) as raised:
                discover_links(self.page, self.settings, Deadline.after(10), 1000, query=self.query)
        self.assertEqual(raised.exception.code, "EMPTY_RESULTS_OBSERVED")
        wheel.assert_not_called()

    def test_hidden_caption_wrong_query_and_loading_do_not_match(self) -> None:
        """Reject deceptive or unrelated copies of the empty-search message."""

        for document in (fixture_html(self.query, hidden=True), fixture_html(self.query, caption=True),
                         fixture_html("khác"), "<main><p>Đang tải...</p></main>"):
            with self.subTest(document=document):
                self.page.set_content(document)
                self.assertFalse(page_has_empty_results(self.page, self.query, 1))

    def test_case_spacing_and_curly_quotes_are_normalized(self) -> None:
        """Recognize equivalent visible query text without requiring exact typography."""

        self.page.set_content(fixture_html("PHÒNG   GYM CALIFORNIA").replace("&quot;", "“", 1).replace("&quot;", "”", 1))
        self.assertTrue(page_has_empty_results(self.page, self.query, 1))

    def test_transient_message_is_not_an_empty_observation(self) -> None:
        """Require a second stable observation before classifying an empty search."""

        with patch("tiktok_scraper.discovery.page_has_empty_results", side_effect=[True, False]):
            with self.assertRaises(TargetUnavailableError) as raised:
                discover_links(self.page, self.settings, Deadline.after(10), 1000, query=self.query)
        self.assertEqual(raised.exception.code, "TARGET_UNAVAILABLE")

    def test_explicit_response_denial_wins_over_visible_empty_message(self) -> None:
        """Do not overwrite a verified access denial with ambiguous empty-page evidence."""

        check = MagicMock(side_effect=AccessDeniedError("Denied"))
        with self.assertRaises(AccessDeniedError):
            discover_links(self.page, self.settings, Deadline.after(10), 1000,
                           query=self.query, response_check=check)

    def test_empty_after_valid_links_reports_interruption(self) -> None:
        """Distinguish data disappearing mid-target from an initially empty search."""

        references = MagicMock(side_effect=[[("creator", "123")], []])
        with patch("tiktok_scraper.discovery.read_video_links", references):
            with self.assertRaises(TargetUnavailableError) as raised:
                discover_links(self.page, self.settings, Deadline.after(10), 1000, query=self.query)
        self.assertEqual(raised.exception.code, "RESULTS_BECAME_UNAVAILABLE")

    def test_browsing_clicks_home_alias_and_scrolls_in_real_dom(self) -> None:
        """Exercise Home alias navigation and record actual action counts in offline Chromium."""

        self.document = '<html><head><meta charset="utf-8"></head><body><a href="/foryou">Đề xuất</a><a href="/explore">Khám phá</a></body></html>'
        settings = replace(self.settings, browsing_enabled=True, browsing_action_min=1, browsing_action_max=1,
                           browsing_scroll_min=1, browsing_scroll_max=1,
                           browsing_wait_min_seconds=0.01, browsing_wait_max_seconds=0.01)
        logger = logging.getLogger("test.real.browsing")
        with self.assertLogs(logger, logging.INFO) as logs:
            browse_between_targets(self.page, settings, Deadline.after(10), logger,
                                   lambda minimum, maximum: minimum)
        self.assertEqual(self.page.url, "https://www.tiktok.com/foryou")
        completed = [record for record in logs.records if record.getMessage() == "browsing_completed"][0]
        self.assertEqual((completed.browsing_action_count, completed.browsing_scroll_count), (1, 1))

    def test_keyword_routes_follow_the_selected_surface(self) -> None:
        """Navigate Top by default while preserving an explicit Video-tab diagnostic route."""

        self.document = '<a href="/@creator/video/123">Video</a>'
        for surface, path in (("top", "/search"), ("video", "/search/video")):
            with self.subTest(surface=surface):
                references = discover_links(self.page, replace(self.settings, keyword_search_surface=surface),
                                            Deadline.after(10), 1, query=self.query)
                self.assertEqual(references, [("creator", "123")])
                self.assertEqual(self.page.url, "https://www.tiktok.com" + path + "?q=" + quote(self.query, safe=""))

    def test_top_mixed_cards_publish_only_matching_video_items(self) -> None:
        """Join Top DOM video references with general-search data, excluding photos and accounts."""

        payload = {"status_code": 0, "data": [
            {"type": 1, "item": sample_item("123", "creator")},
            {"type": 1, "item": sample_item("456", "photos")},
            {"type": 4, "user": {"id": "789", "uniqueId": "account"}},
        ]}
        self.document = '''<a href="/@creator/video/123">Video</a>
            <a href="/@photos/photo/456">Photo</a><a href="/@account">Account</a>
            <script>fetch('/api/search/general/full/?keyword=fixture');</script>'''
        self.page.route("**/api/search/general/full/**", lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(payload)))
        settings = replace(self.settings, keyword_limit=1, initial_wait_min_seconds=0.1, initial_wait_max_seconds=0.1)
        records = collect_keyword(self.page, self.query, settings)
        self.assertEqual([record["external_id"] for record in records], ["123"])
        self.assertEqual(records[0]["source_specific"]["tiktok"], {
            "discovery_surface": "search_top_web", "item_surface": "search_general_full_api", "result_rank": 1})
