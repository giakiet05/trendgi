"""Fetch bounded public subtitle text with domain, MIME and redirect checks."""

import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from scraper_shared.diagnostics import log_failure
from scraper_shared.transcripts.models import TranscriptError, TranscriptSettings


def validate_url(url: str, domains: tuple[str, ...]) -> None:
    """Allow HTTPS platform/CDN URLs only; reject credentials, ports and explicit media."""

    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        valid = (parsed.scheme == "https" and not parsed.username and not parsed.password
                 and parsed.port in (None, 443)
                 and any(host == name or host.endswith("." + name) for name in domains))
    except ValueError:
        valid = False
    if not valid:
        raise TranscriptError("INVALID_RESOURCE_URL")
    if re.search(r"\.(?:mp4|m4a|mp3|webm|m3u8|m4s|ts)$", parsed.path, re.IGNORECASE):
        raise TranscriptError("MEDIA_RESOURCE_REJECTED")


class SafeRedirects(HTTPRedirectHandler):
    """Validate each redirect before making the next request."""

    def __init__(self, domains: tuple[str, ...]) -> None:
        """Retain the configured domain boundary for every redirected request."""

        super().__init__()
        self._domains = domains

    def redirect_request(self, request, response, code, message, headers, new_url):
        """Reject off-platform redirects; otherwise preserve urllib redirect behavior."""

        validate_url(new_url, self._domains)
        return super().redirect_request(request, response, code, message, headers, new_url)


class SubtitleHttpClient:
    """Use standard-library HTTP without cookies, video downloads or automatic retries."""

    def __init__(self, settings: TranscriptSettings | None = None) -> None:
        """Create a redirect-checked opener without contacting external services."""

        self.settings = settings or TranscriptSettings()
        self._opener = build_opener(SafeRedirects(self.settings.allowed_domains))

    def fetch(self, url: str, deadline: float, *, captions: bool = False,
              expected_format: str | None = None, post_body: dict | None = None) -> str:
        """Return bounded text before deadline; reject binary/error responses with safe codes."""

        validate_url(url, self.settings.allowed_domains)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TranscriptError("TIMEOUT")
        headers = {"User-Agent": self.settings.user_agent, "Accept-Language": self.settings.accept_language,
                   "Accept-Encoding": "identity"}
        if post_body is not None:
            headers["Content-Type"] = "application/json"
        request = Request(url, data=json.dumps(post_body).encode() if post_body is not None else None, headers=headers)  # noqa: S310 - validate_url() checked scheme and allowed domain above
        limit = self.settings.max_caption_bytes if captions else self.settings.max_page_bytes
        try:
            with self._opener.open(request, timeout=min(self.settings.socket_timeout_seconds, remaining)) as response:
                validate_url(response.geturl(), self.settings.allowed_domains)
                if response.status != 200:
                    raise TranscriptError("HTTP_ERROR")
                mime = response.headers.get_content_type()
                prefix = b""
                if not (mime.startswith("text/") or mime in {
                    "application/json", "application/xml", "application/ttml+xml", "application/x-subrip",
                }):
                    if not captions or expected_format != "webvtt":
                        raise TranscriptError("NON_TEXT_RESOURCE_REJECTED")
                    # TikTok may label an explicitly advertised WebVTT track as video/mp4.
                    prefix = response.read(64)
                    if not prefix.lstrip(b"\xef\xbb\xbf \n\r\t").startswith(b"WEBVTT"):
                        raise TranscriptError("NON_TEXT_RESOURCE_REJECTED")
                chunks, size = [prefix], len(prefix)
                while True:
                    if time.monotonic() >= deadline:
                        raise TranscriptError("TIMEOUT")
                    part = response.read1(min(self.settings.read_chunk_bytes, limit + 1 - size))
                    size += len(part)
                    if size > limit:
                        raise TranscriptError("RESOURCE_TOO_LARGE")
                    chunks.append(part)
                    if not part:
                        break
                return b"".join(chunks).decode("utf-8-sig")
        except HTTPError as error:
            code = {403: "ACCESS_DENIED", 429: "RATE_LIMITED", 401: "LOGIN_REQUIRED"}.get(error.code, "HTTP_ERROR")
            log_failure(error, stage="transcript", error_code=code, timeout_seconds=self.settings.socket_timeout_seconds)
            error.close()
            raise TranscriptError(code) from None
        except (URLError, TimeoutError, OSError) as failure:
            log_failure(failure, stage="transcript", error_code="NETWORK_ERROR", timeout_seconds=self.settings.socket_timeout_seconds)
            raise TranscriptError("NETWORK_ERROR") from None
        except UnicodeDecodeError as failure:
            log_failure(failure, stage="transcript", error_code="INVALID_TEXT_ENCODING")
            raise TranscriptError("INVALID_TEXT_ENCODING") from None
