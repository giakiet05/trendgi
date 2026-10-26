"""Verify bounded extraction from TikTok profile and search response payloads."""

import unittest

from tiktok_scraper.errors import AccessDeniedError, RateLimitedError
from tiktok_scraper.responses import PROFILE_ITEMS_PATH, SEARCH_ITEMS_PATH, TikTokItemCapture
from test_parser_config import sample_item


class FakeResponse:
    """Expose the small Playwright response surface used by the capture callback."""

    def __init__(self, url: str, status: int, payload: object = None, *, raises: bool = False) -> None:
        """Store a controlled URL, status, and decoded JSON result."""

        self.url = url
        self.status = status
        self.payload = payload
        self.raises = raises

    def json(self) -> object:
        """Return the controlled payload or simulate an unavailable response body."""

        if self.raises:
            raise RuntimeError("body unavailable")
        return self.payload


class ResponseCaptureTests(unittest.TestCase):
    """Accept exact item endpoints while ignoring unrelated browser traffic."""

    def test_profile_and_search_payloads_extract_nested_items(self) -> None:
        """Find item dictionaries regardless of their endpoint-specific wrapper shape."""

        profile = TikTokItemCapture(PROFILE_ITEMS_PATH)
        profile.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/?cursor=0", 200, {"itemList": [sample_item("123")]}))
        self.assertEqual(profile.get("123")["id"], "123")
        search = TikTokItemCapture(SEARCH_ITEMS_PATH)
        search.observe(FakeResponse("https://www.tiktok.com/api/search/item/full/?q=topic", 200, {"data": [{"item": sample_item("456", "another")}]},))
        self.assertEqual(search.get("456")["author"]["uniqueId"], "another")

    def test_unrelated_invalid_and_failed_bodies_are_not_items(self) -> None:
        """Ignore other traffic and count matching malformed responses without raising."""

        capture = TikTokItemCapture(PROFILE_ITEMS_PATH)
        capture.observe(FakeResponse("https://www.tiktok.com/api/recommend/item_list/", 200, {"itemList": [sample_item("123")]}))
        capture.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/", 500, {}))
        capture.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/", 200, raises=True))
        capture.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/", 200, {"itemList": []}))
        self.assertEqual(capture.items, {})
        self.assertEqual(capture.invalid_response_count, 3)

    def test_explicit_denials_are_preserved_as_circuit_breakers(self) -> None:
        """Convert public item endpoint 403 and 429 statuses to stable source errors."""

        for status, error_type in ((403, AccessDeniedError), (429, RateLimitedError)):
            with self.subTest(status=status):
                capture = TikTokItemCapture(PROFILE_ITEMS_PATH)
                capture.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/", status))
                self.assertIsInstance(capture.failure, error_type)
