"""Verify bounded extraction from TikTok profile and search response payloads."""

import unittest

from tiktok_scraper.errors import AccessDeniedError, RateLimitedError
from tiktok_scraper.responses import PROFILE_ITEMS_PATH, SEARCH_ITEMS_PATH, TikTokItemCapture
from tiktok_scraper.responses import retry_after_seconds
from tiktok_scraper.timeouts import Deadline
from unittest.mock import MagicMock
from tiktok_scraper.errors import TargetUnavailableError
from test_parser_config import sample_item


class FakeResponse:
    """Expose the small Playwright response surface used by the capture callback."""

    def __init__(self, url: str, status: int, payload: object = None, *, raises: bool = False) -> None:
        """Store a controlled URL, status, and decoded JSON result."""

        self.url = url
        self.status = status
        self.payload = payload
        self.raises = raises
        self.headers = {}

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
        self.assertEqual(capture.invalid_response_count, 2)
        self.assertEqual(capture.empty_response_count, 1)

    def test_explicit_denials_are_preserved_as_circuit_breakers(self) -> None:
        """Convert public item endpoint 403 and 429 statuses to stable source errors."""

        for status, error_type in ((403, AccessDeniedError), (429, RateLimitedError)):
            with self.subTest(status=status):
                capture = TikTokItemCapture(PROFILE_ITEMS_PATH)
                capture.observe(FakeResponse("https://www.tiktok.com/api/post/item_list/", status))
                self.assertIsInstance(capture.failure, error_type)

    def test_retry_after_and_safe_response_evidence(self) -> None:
        """Retain a server wait and numeric diagnostics without leaking request parameters."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        response = FakeResponse("https://www.tiktok.com" + SEARCH_ITEMS_PATH + "?secret=sentinel", 429)
        response.headers = {"retry-after": "12"}
        capture.observe(response)
        self.assertEqual(capture.failure.retry_after_seconds, 12)
        self.assertNotIn("sentinel", str(capture.summary()))
        self.assertEqual(capture.summary()["http_status"], 429)

    def test_application_error_is_not_a_valid_empty_response(self) -> None:
        """Record unknown application failure codes without calling them rate limits."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        capture.observe(FakeResponse("https://www.tiktok.com" + SEARCH_ITEMS_PATH, 200,
                                     {"status_code": 12345, "data": []}))
        self.assertEqual((capture.application_code, capture.empty_response_count, capture.invalid_response_count), (12345, 0, 1))
        self.assertIsNone(capture.failure)

    def test_valid_response_recovers_earlier_malformed_payload(self) -> None:
        """Keep historical diagnostics without treating a recovered response as terminal failure."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        url = "https://www.tiktok.com" + SEARCH_ITEMS_PATH
        capture.observe(FakeResponse(url, 200, raises=True))
        self.assertTrue(capture.last_response_invalid)
        capture.observe(FakeResponse(url, 200, {"status_code": 0, "data": [{"item": sample_item("123")}]}))
        self.assertFalse(capture.last_response_invalid)
        self.assertEqual(capture.invalid_response_count, 1)
        capture.observe(FakeResponse(url, 500, {}))
        self.assertTrue(capture.last_response_invalid)

    def test_rejected_application_payload_counts_candidates_without_accepting_them(self) -> None:
        """Distinguish rejected item-bearing data from a response that truly has no candidates."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        url = "https://www.tiktok.com" + SEARCH_ITEMS_PATH
        capture.observe(FakeResponse(url, 200, {"status_code": 203, "data": [{"item": sample_item("123")}]}))
        self.assertEqual(capture.summary()["response_candidate_count"], 1)
        self.assertEqual(capture.summary()["response_item_count"], 0)
        self.assertIsNone(capture.get("123"))
        self.assertTrue(capture.last_response_invalid)
        capture.observe(FakeResponse(url, 200, {"status_code": 203, "data": []}))
        self.assertEqual(capture.summary()["response_candidate_count"], 0)
        capture.observe(FakeResponse(url, 200, raises=True))
        self.assertIsNone(capture.summary()["response_candidate_count"])
        capture.observe(FakeResponse(url, 429))
        self.assertIsNone(capture.summary()["response_candidate_count"])

    def test_pending_request_finishes_before_next_scroll(self) -> None:
        """Pump page events until a known outstanding item request completes."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        request = MagicMock(url="https://www.tiktok.com" + SEARCH_ITEMS_PATH)
        capture.request_started(request)
        page = MagicMock()
        page.wait_for_timeout.side_effect = lambda milliseconds: capture.request_finished(request)
        capture.check(page, Deadline.after(5), 1)
        page.wait_for_timeout.assert_called_once()

    def test_pending_request_timeout_is_explicit(self) -> None:
        """Bound a loading request instead of issuing repeated scrolls while it is pending."""

        capture = TikTokItemCapture(SEARCH_ITEMS_PATH)
        capture.request_started(MagicMock(url="https://www.tiktok.com" + SEARCH_ITEMS_PATH))
        with self.assertRaises(TargetUnavailableError) as raised:
            capture.check(MagicMock(), Deadline.after(5), 0)
        self.assertEqual(raised.exception.code, "RESULTS_LOADING_TIMEOUT")

    def test_retry_after_invalid_inputs_and_http_date(self) -> None:
        """Accept server delay/date syntax and reject nonfinite or invalid waits."""

        for value in (None, "invalid", "nan", "inf"):
            self.assertIsNone(retry_after_seconds(value))
        self.assertEqual(retry_after_seconds("0"), 0)
        self.assertEqual(retry_after_seconds("Wed, 01 Jan 2020 00:00:00 GMT"), 0)
