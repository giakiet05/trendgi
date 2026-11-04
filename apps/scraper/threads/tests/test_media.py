"""Verify actual DOM image ownership and carousel completeness in offline Chromium."""

from importlib.resources import files
import unittest
from unittest.mock import MagicMock, patch

from playwright.sync_api import sync_playwright

from threads_scraper.collector import complete_card_media
from threads_scraper.timeouts import Deadline
from threads_scraper.parser import card_event
from scraper_shared.validation import validate_raw_post


class ThreadImageTests(unittest.TestCase):
    """Keep attachment ownership separate from profile and embedded quote images."""

    def test_ordered_images_exclude_avatars_and_quoted_post(self) -> None:
        """Execute the production extraction script against a fully controlled page."""

        script = files("threads_scraper").joinpath("scripts/profile_cards.js").read_text()
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route("**/*", lambda route: route.abort())
                page.set_content('''<article>
                    <a href="https://www.threads.com/@outer"><img width="100" src="https://cdn.example/avatar"></a>
                    <a href="https://www.threads.com/@outer/post/outer"><time datetime="2026-11-03T00:00:00Z">1h</time></a>
                    <p>Image post</p><img width="400" src="https://cdn.example/one"><img width="400" src="https://cdn.example/two">
                    <div><a href="https://www.threads.com/@inner/post/inner">Quoted</a><img width="400" src="https://cdn.example/quoted"></div>
                    <button title="Like">Like</button>
                </article>''')
                cards = page.locator('a[href*="/post/"]').evaluate_all(script, {"expectedUsername": "outer"})
                self.assertEqual(len(cards), 1)
                self.assertEqual(cards[0]["images"], ["https://cdn.example/one", "https://cdn.example/two"])
                self.assertEqual(cards[0]["mediaCompleteness"], "COMPLETE")
                event = card_event(cards[0], "outer", {})
                validate_raw_post(event)
                self.assertEqual([ref["position"] for ref in event["content"]["media"]], [0, 1])
            finally:
                browser.close()

    def test_partial_carousel_is_not_claimed_complete(self) -> None:
        """Retain visible images when detail inspection cannot identify the owning post."""

        page = MagicMock()
        detail = page.context.new_page.return_value
        detail.locator.return_value.evaluate_all.return_value = []
        card = {"href": "https://www.threads.com/@outer/post/outer", "username": "outer", "shortcode": "outer", "images": ["https://cdn.example/one"], "expectedImages": 3, "mediaCompleteness": "PARTIAL"}
        with patch("threads_scraper.collector.navigate"), patch("threads_scraper.collector.check_page_access"):
            result = complete_card_media(page, card, Deadline.after(3))
        self.assertEqual(result["mediaCompleteness"], "PARTIAL")
        self.assertEqual(result["images"], card["images"])
        detail.close.assert_called_once()

    def test_detail_carousel_merges_images_without_replacing_post_metrics(self) -> None:
        """Complete the media set while leaving the original observation timestamp intact."""

        page = MagicMock()
        detail = page.context.new_page.return_value
        detail.locator.return_value.evaluate_all.return_value = [{"shortcode": "outer", "images": ["https://cdn.example/one", "https://cdn.example/two"], "expectedImages": 2, "mediaCompleteness": "COMPLETE"}]
        card = {"href": "https://www.threads.com/@outer/post/outer", "username": "outer", "shortcode": "outer", "timestamp": "original", "images": ["https://cdn.example/one"], "expectedImages": 2, "mediaCompleteness": "PARTIAL"}
        with patch("threads_scraper.collector.navigate"), patch("threads_scraper.collector.check_page_access"):
            result = complete_card_media(page, card, Deadline.after(3))
        self.assertEqual(result["mediaCompleteness"], "COMPLETE")
        self.assertEqual(result["timestamp"], "original")
        self.assertEqual(len(result["images"]), 2)
