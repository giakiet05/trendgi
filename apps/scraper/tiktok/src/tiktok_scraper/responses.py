"""Capture public TikTok item payloads already loaded by profile and search pages."""

from collections.abc import Iterator
from urllib.parse import urlsplit

from playwright.sync_api import Response

from tiktok_scraper.errors import AccessDeniedError, RateLimitedError


PROFILE_ITEMS_PATH = "/api/post/item_list/"
SEARCH_ITEMS_PATH = "/api/search/item/full/"


def _item_dicts(value: object) -> Iterator[dict]:
    """Yield nested dictionaries that have the stable shape required for a video item."""

    if isinstance(value, dict):
        video_id = value.get("id")
        if str(video_id).isdecimal() and isinstance(value.get("author"), dict) and isinstance(value.get("video"), dict):
            yield value
            return
        for child in value.values():
            yield from _item_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from _item_dicts(child)


class TikTokItemCapture:
    """Collect validated items from one expected public response surface.

    The callback intentionally retains only item dictionaries and safe status state;
    raw response bodies and request query parameters are never logged or persisted.
    """

    def __init__(self, endpoint_path: str) -> None:
        """Initialize an ordered item store for one exact TikTok API path."""

        self.endpoint_path = endpoint_path
        self.items: dict[str, dict] = {}
        self.failure: AccessDeniedError | RateLimitedError | None = None
        self.invalid_response_count = 0

    def observe(self, response: Response) -> None:
        """Process a matching response without allowing callback errors to stop Playwright."""

        try:
            path = urlsplit(response.url).path
        except (TypeError, ValueError):
            return
        if path != self.endpoint_path:
            return
        if response.status == 403:
            self.failure = AccessDeniedError("TikTok denied its public item response")
            return
        if response.status == 429:
            self.failure = RateLimitedError("TikTok rate-limited its public item response")
            return
        if response.status != 200:
            self.invalid_response_count += 1
            return
        try:
            payload = response.json()
        except Exception:  # Playwright may expose protocol-specific body failures here.
            self.invalid_response_count += 1
            return
        found = False
        for item in _item_dicts(payload):
            found = True
            self.items.setdefault(str(item["id"]), item)
        if not found:
            self.invalid_response_count += 1

    def get(self, video_id: str) -> dict | None:
        """Return the captured item for an exact discovered video ID, if observed."""

        return self.items.get(video_id)
