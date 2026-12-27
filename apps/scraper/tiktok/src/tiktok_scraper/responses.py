"""Capture public TikTok item payloads already loaded by profile and search pages."""

import math
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from playwright.sync_api import Page, Request, Response

from tiktok_scraper.errors import (
    AccessDeniedError,
    RateLimitedError,
    TargetUnavailableError,
)
from tiktok_scraper.timeouts import Deadline

PROFILE_ITEMS_PATH = "/api/post/item_list/"
SEARCH_ITEMS_PATH = "/api/search/item/full/"
GENERAL_SEARCH_ITEMS_PATH = "/api/search/general/full/"


def retry_after_seconds(value: str | None) -> float | None:
    """Parse a Retry-After delay/date; return None for invalid or nonfinite input."""

    if value is None:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            seconds = (date - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            return None
    return max(0, seconds) if math.isfinite(seconds) else None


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
        # A 403 stays; a 429 is cleared by a later response with items, because the page then retried it itself.
        self.failure: AccessDeniedError | RateLimitedError | None = None
        self.last_rate_limit: RateLimitedError | None = None
        self.invalid_response_count = 0
        self.response_count = 0
        self.http_status: int | None = None
        self.application_code: int | None = None
        self.response_candidate_count: int | None = None
        self.empty_response_count = 0
        self.last_response_invalid = False
        # Matching requests still open, by identity, with their start time and whether a response arrived.
        self._pending: dict[int, float] = {}
        self._responded: set[int] = set()

    @property
    def rate_limited(self) -> bool:
        """Tell whether the list ended in a 429 that no later response made up for."""

        return isinstance(self.failure, RateLimitedError)

    def request_started(self, request: Request) -> None:
        """Track only matching public item requests while retaining no request contents."""

        if urlsplit(request.url).path == self.endpoint_path:
            self._pending[id(request)] = time.monotonic()

    def request_finished(self, request: Request) -> None:
        """Release a completed or failed matching request from the bounded wait set."""

        self._pending.pop(id(request), None)
        self._responded.discard(id(request))

    def check(self, page: Page, budget: Deadline, timeout: float) -> None:
        """Wait for existing item requests before another scroll; raise safe failures.

        A 429 is not raised here: the caller first keeps the items that arrived before it, then decides.
        """

        until = time.monotonic() + budget.timeout(timeout)
        while self._pending:
            if self.failure is not None and not self.rate_limited:
                raise self.failure
            if time.monotonic() >= until:
                raise TargetUnavailableError("TikTok item request did not finish", code="RESULTS_LOADING_TIMEOUT")
            budget.wait(page, min(0.1, max(0.001, until - time.monotonic())))
        if self.failure is not None and not self.rate_limited:
            raise self.failure

    def summary(self) -> dict[str, int | None]:
        """Return allowlisted response evidence without URLs, headers, or raw JSON."""

        now = time.monotonic()
        return {"response_count": self.response_count, "http_status": self.http_status,
                "application_code": self.application_code, "invalid_response_count": self.invalid_response_count,
                "empty_response_count": self.empty_response_count, "response_item_count": len(self.items),
                "response_candidate_count": self.response_candidate_count,
                "pending_request_count": len(self._pending),
                "pending_responded_count": len(self._responded & self._pending.keys()),
                "oldest_pending_seconds": round(now - min(self._pending.values()), 1) if self._pending else None}

    def observe(self, response: Response) -> None:
        """Process a matching response without allowing callback errors to stop Playwright."""

        try:
            path = urlsplit(response.url).path
        except (TypeError, ValueError):
            return
        if path != self.endpoint_path:
            return
        try:
            self._responded.add(id(response.request))
        except (AttributeError, TypeError):
            pass
        self.response_count += 1
        self.http_status = response.status
        self.application_code = None
        self.response_candidate_count = None
        self.last_response_invalid = True
        if response.status == 403:
            self.failure = AccessDeniedError("TikTok denied its public item response")
            return
        if response.status == 429:
            self.last_rate_limit = RateLimitedError("TikTok rate-limited its public item response",
                                                    retry_after_seconds=retry_after_seconds(response.headers.get("retry-after")))
            if not isinstance(self.failure, AccessDeniedError):
                self.failure = self.last_rate_limit
            return
        if response.status != 200:
            self.invalid_response_count += 1
            return
        try:
            payload = response.json()
        except Exception:  # Playwright may expose protocol-specific body failures here.
            self.invalid_response_count += 1
            return
        # Count before rejecting application errors so zero accepted items is not
        # mistaken for evidence that the response itself contained no item data.
        candidates = list(_item_dicts(payload))
        self.response_candidate_count = len(candidates)
        found = False
        if isinstance(payload, dict):
            code = payload.get("status_code")
            if isinstance(code, int) and not isinstance(code, bool):
                self.application_code = code
                if code != 0:
                    self.invalid_response_count += 1
                    return
        for item in candidates:
            found = True
            self.items.setdefault(str(item["id"]), item)
        if not found:
            if isinstance(payload, dict) and any(isinstance(payload.get(key), list) and not payload[key] for key in ("itemList", "data")):
                self.empty_response_count += 1
                self.last_response_invalid = False
            else:
                self.invalid_response_count += 1
        else:
            self.last_response_invalid = False
            if self.rate_limited:
                self.failure = None

    def get(self, video_id: str) -> dict | None:
        """Return the captured item for an exact discovered video ID, if observed."""

        return self.items.get(video_id)
