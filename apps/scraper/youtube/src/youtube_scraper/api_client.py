"""Adapt the experiment's urllib YouTube client with safe errors and bounded requests."""

import json
import time
from contextlib import AbstractContextManager
from http.client import HTTPException
from typing import BinaryIO, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from scraper_shared.diagnostics import log_failure

from youtube_scraper.errors import (
    CrawlTimeoutError,
    TargetUnavailableError,
    YouTubeError,
)
from youtube_scraper.timeouts import Deadline

API_ROOT = "https://www.googleapis.com/youtube/v3"


class HttpOpener(Protocol):
    """Describe the replaceable urllib transport used by offline tests."""

    def open(self, request: Request, *, timeout: float) -> AbstractContextManager[BinaryIO]:
        """Open a bounded HTTPS request or raise an HTTP/network failure."""


class NoRedirect(HTTPRedirectHandler):
    """Prevent credential-bearing API requests from following another origin."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        """Reject redirects so urllib raises HTTPError instead of forwarding the key."""

        return None


def _http_failure(error: HTTPError) -> YouTubeError:
    """Classify only known API reasons, never exposing response messages or URLs."""

    try:
        payload = json.loads(error.read(8192))
    except (ValueError, OSError, HTTPException):
        payload = {}
    finally:
        error.close()
    body = payload.get("error", {}) if isinstance(payload, dict) else {}
    reasons = set()
    if isinstance(body, dict):
        for field in ("errors", "details"):
            entries = body.get(field, [])
            if isinstance(entries, list):
                reasons.update(item.get("reason") for item in entries if isinstance(item, dict) and isinstance(item.get("reason"), str))
    if reasons & {"quotaExceeded", "dailyLimitExceeded"}:
        return YouTubeError("YouTube API quota is exhausted", code="QUOTA_EXCEEDED")
    if error.code == 401 or reasons & {"keyInvalid", "API_KEY_INVALID"}:
        return YouTubeError("YouTube API key is missing or invalid", code="API_KEY_INVALID")
    if error.code == 403:
        return YouTubeError("YouTube API access is forbidden", code="API_FORBIDDEN")
    if error.code == 429:
        return YouTubeError("YouTube API rate limited this poll", code="RATE_LIMITED")
    if 300 <= error.code < 400:
        return YouTubeError("YouTube API redirect was blocked", code="API_REDIRECT_BLOCKED")
    if error.code == 404 or error.code == 400:
        return TargetUnavailableError("YouTube target request was rejected", code="TARGET_REQUEST_REJECTED")
    return YouTubeError("YouTube API returned an unsuccessful HTTP status")


class YouTubeApiClient:
    """Request the experiment's official endpoints without exposing the configured key."""

    def __init__(self, api_key: str, timeout_seconds: float = 30, *, opener: HttpOpener | None = None) -> None:
        """Bind credentials and an injectable transport; no request is made here."""

        self._api_key = api_key
        self._timeout_seconds = timeout_seconds
        self._opener = opener if opener is not None else build_opener(NoRedirect())

    def with_timeout(self, timeout_seconds: float) -> YouTubeApiClient:
        """Copy the client with a poll-specific timeout and the same transport/key."""

        return YouTubeApiClient(self._api_key, timeout_seconds, opener=self._opener)

    def get(self, endpoint: str, params: dict[str, str], deadline: Deadline) -> dict:
        """Return one JSON API page or raise a sanitized, deadline-aware source failure."""

        if not self._api_key:
            raise YouTubeError("Configure YOUTUBE_API_KEY before collection", code="API_KEY_MISSING")
        if endpoint not in {"channels", "playlistItems", "videos", "search"}:
            raise ValueError("Unsupported YouTube API endpoint")
        request = Request(f"{API_ROOT}/{endpoint}?{urlencode({**params, 'key': self._api_key})}", headers={"Accept": "application/json"})  # noqa: S310 - fixed https API_ROOT and an allow-listed endpoint
        started_at = time.monotonic()
        stage = "navigation"
        http_status = None
        try:
            with self._opener.open(request, timeout=deadline.timeout(self._timeout_seconds)) as response:
                http_status = getattr(response, "status", None)
                chunks = []
                while True:
                    deadline.remaining()
                    chunk = response.read1(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                deadline.remaining()
                stage = "parse"
                payload = json.loads(b"".join(chunks))
        except HTTPError as error:
            failure = _http_failure(error)
            log_failure(error, source="youtube", stage=stage, error_code=failure.code,
                        started_at=started_at, timeout_seconds=self._timeout_seconds)
            raise failure from None
        except (URLError, TimeoutError, OSError, HTTPException) as failure:
            log_failure(failure, source="youtube", stage=stage, error_code="REQUEST_FAILED",
                        started_at=started_at, timeout_seconds=self._timeout_seconds)
            try:
                deadline.remaining()
            except CrawlTimeoutError as error:
                raise error from None
            raise TargetUnavailableError("YouTube API request did not complete", code="REQUEST_FAILED") from None
        except (ValueError, UnicodeError) as failure:
            log_failure(failure, source="youtube", stage="parse", error_code="INVALID_API_RESPONSE",
                        started_at=started_at, timeout_seconds=self._timeout_seconds, http_status=http_status)
            raise TargetUnavailableError("YouTube API returned invalid JSON", code="INVALID_API_RESPONSE") from None
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            log_failure(TargetUnavailableError("Invalid items collection", code="INVALID_API_RESPONSE"),
                        source="youtube", stage="parse", started_at=started_at)
            raise TargetUnavailableError("YouTube API returned an invalid items collection", code="INVALID_API_RESPONSE")
        return payload
