"""Verify bounded browser discovery without contacting TikTok."""

import unittest
from unittest.mock import Mock, patch

from tiktok_browser_search import discover_links, page_has_challenge, read_video_links


class BrowserSearchTests(unittest.TestCase):
    """Check challenge handling, URL deduplication, and search stop conditions."""

    def test_page_has_challenge(self) -> None:
        """Recognize a verification page without treating normal results as blocked."""
        page = Mock()
        page.locator.return_value.inner_text.return_value = "Drag the slider to verify"
        self.assertTrue(page_has_challenge(page))
        page.locator.return_value.inner_text.return_value = "Search results"
        self.assertFalse(page_has_challenge(page))

    def test_read_video_links_deduplicates_ids(self) -> None:
        """Keep one canonical URL per observed numeric video ID."""
        page = Mock()
        page.locator.return_value.evaluate_all.return_value = [
            "https://www.tiktok.com/@first/video/123?lang=vi",
            "https://www.tiktok.com/@second/video/123",
            "https://www.tiktok.com/@second/video/456",
        ]
        self.assertEqual(read_video_links(page, 10), [
            "https://www.tiktok.com/@first/video/123",
            "https://www.tiktok.com/@second/video/456",
        ])

    @patch("tiktok_browser_search.read_video_links")
    @patch("tiktok_browser_search.page_has_challenge")
    def test_discovery_stops_at_limit(self, challenge: Mock, links: Mock) -> None:
        """Stop once the bounded search has enough distinct links."""
        page = Mock()
        page.goto.return_value.status = 200
        challenge.return_value = False
        links.return_value = ["https://www.tiktok.com/@first/video/123"]
        result = discover_links(page, "bạo loạn pháp", 1, 5)
        self.assertEqual(result[1], "limit")
        self.assertEqual(len(result[0]), 1)
        page.mouse.move.assert_called_once_with(800, 650)
        page.evaluate.assert_not_called()

    @patch("tiktok_browser_search.read_video_links")
    @patch("tiktok_browser_search.page_has_challenge", return_value=False)
    def test_profile_discovery_keeps_requested_creator(self, challenge: Mock, links: Mock) -> None:
        """Ignore suggested creators when collecting a seed profile."""
        page = Mock()
        page.goto.return_value.status = 200
        links.return_value = [
            "https://www.tiktok.com/@other/video/123",
            "https://www.tiktok.com/@vtv24news/video/456",
        ]
        observed, reason = discover_links(page, None, 1, 5, username="vtv24news")
        self.assertEqual(observed, ["https://www.tiktok.com/@vtv24news/video/456"])
        self.assertEqual(reason, "limit")
        page.goto.assert_called_once_with("https://www.tiktok.com/@vtv24news", wait_until="domcontentloaded", timeout=45_000)

    @patch("tiktok_browser_search.page_has_challenge", return_value=True)
    def test_discovery_reports_challenge_without_waiting(self, challenge: Mock) -> None:
        """Report a blocked search instead of presenting zero links as success."""
        page = Mock()
        page.goto.return_value.status = 200
        self.assertEqual(discover_links(page, "topic", 10, 5), ([], "challenge"))


if __name__ == "__main__":
    unittest.main()
