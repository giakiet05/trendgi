"""Download bounded public images and archive them without coupling to a browser."""

from __future__ import annotations

import hashlib
import ipaddress
import math
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from trend_contracts.contracts import MediaReference, RawPostEvent

from scraper_shared.diagnostics import copy_diagnostic_context, log_failure
from scraper_shared.storage import ObjectStore, S3ObjectStore, S3Settings, StorageError


def image_reference(url: str, *, role: str = "thumbnail", position: int = 0) -> MediaReference:
    """Return an observed source reference before any archive attempt occurs."""

    return {"role": role, "position": position, "original_url": url, "status": "NOT_REQUESTED",
            "storage": None, "error_code": None}


class MediaError(RuntimeError):
    """Expose a safe media failure code and whether bounded retry is appropriate."""

    def __init__(self, code: str, *, retryable: bool = False) -> None:
        """Store a stable code without retaining a signed URL or raw HTTP exception."""

        super().__init__(code)
        self.code = code
        self.retryable = retryable


class ImageDownloader(Protocol):
    """Return image bytes and MIME type within supplied resource bounds."""

    def download(self, url: str, deadline: float, max_bytes: int) -> tuple[bytes, str]:
        """Raise MediaError when download, size, format, or deadline validation fails."""


def public_image_url(url: str) -> None:
    """Reject non-public HTTPS destinations, including each redirected destination."""

    try:
        parsed = urlsplit(url)
        allowed = parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password and parsed.port in {None, 443}
    except ValueError:
        allowed = False
    if not allowed:
        raise MediaError("MEDIA_URL_REJECTED")
    try:
        addresses = socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM)
    except OSError as failure:
        log_failure(failure, stage="media", error_code="MEDIA_DNS_FAILED")
        raise MediaError("MEDIA_DNS_FAILED", retryable=True) from None
    if not addresses or any(not ipaddress.ip_address(address[4][0]).is_global for address in addresses):
        raise MediaError("MEDIA_URL_REJECTED")


class ImageRedirectHandler(HTTPRedirectHandler):
    """Apply public destination validation to redirects before sending a request."""

    max_redirections = 3

    def redirect_request(self, request, fp, code, msg, headers, newurl):
        """Preserve urllib redirect behavior only after checking the new image URL."""

        public_image_url(newurl)
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def image_mime(data: bytes) -> str:
    """Recognize supported raster signatures; reject HTML and misleading headers."""

    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:6] in {b"GIF87a", b"GIF89a"}:
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[4:8] == b"ftyp" and any(brand in data[8:32] for brand in (b"avif", b"avis")):
        return "image/avif"
    raise MediaError("MEDIA_INVALID_IMAGE")


class HTTPImageDownloader:
    """Fetch public CDN images with standard-library HTTP and bounded buffering."""

    def download(self, url: str, deadline: float, max_bytes: int) -> tuple[bytes, str]:
        """Read at most max_bytes, validating MIME and the remaining wall-clock budget."""

        public_image_url(url)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise MediaError("MEDIA_TIMEOUT")
        opener = build_opener(ProxyHandler({}), ImageRedirectHandler())
        request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "image/*"})  # noqa: S310 - public_image_url() validated scheme and host above
        try:
            with opener.open(request, timeout=min(15, remaining)) as response:
                mime = response.headers.get_content_type()
                if not mime.startswith("image/"):
                    raise MediaError("MEDIA_INVALID_IMAGE")
                length = response.headers.get("Content-Length")
                if length and int(length) > max_bytes:
                    raise MediaError("MEDIA_TOO_LARGE")
                data = bytearray()
                while True:
                    if time.monotonic() >= deadline:
                        raise MediaError("MEDIA_TIMEOUT")
                    chunk = response.read(min(65536, max_bytes + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise MediaError("MEDIA_TOO_LARGE")
                if time.monotonic() >= deadline:
                    raise MediaError("MEDIA_TIMEOUT")
                detected = image_mime(bytes(data))
                if mime != detected and not (mime == "image/jpg" and detected == "image/jpeg"):
                    raise MediaError("MEDIA_INVALID_IMAGE")
                return bytes(data), detected
        except HTTPError as error:
            log_failure(error, stage="media", error_code="MEDIA_HTTP_" + str(error.code))
            raise MediaError("MEDIA_HTTP_" + str(error.code), retryable=error.code in {408, 429} or error.code >= 500) from None
        except (URLError, TimeoutError, OSError) as failure:
            log_failure(failure, stage="media", error_code="MEDIA_DOWNLOAD_FAILED")
            raise MediaError("MEDIA_DOWNLOAD_FAILED", retryable=True) from None
        except ValueError as failure:
            log_failure(failure, stage="media", error_code="MEDIA_INVALID_RESPONSE")
            raise MediaError("MEDIA_INVALID_RESPONSE") from None


@dataclass(frozen=True, slots=True)
class MediaSettings:
    """Bound download concurrency, per-image work, and memory usage."""

    workers: int = 4
    max_bytes: int = 20 * 1024 * 1024
    timeout_seconds: float = 120
    attempts: int = 3

    def __post_init__(self) -> None:
        """Reject invalid limits before starting a thread pool or making requests."""

        if type(self.workers) is not int or not 1 <= self.workers <= 32 or type(self.max_bytes) is not int or self.max_bytes < 1 or type(self.attempts) is not int or not 1 <= self.attempts <= 3 or not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("Invalid media archive limits")


class MediaArchiver:
    """Archive batch images with injected network/storage boundaries and hash reuse."""

    def __init__(self, store: ObjectStore, downloader: ImageDownloader, settings: MediaSettings = MediaSettings(), *, sleep: Callable[[float], None] = time.sleep) -> None:
        """Bind dependencies without network access; methods report failures per image."""

        self.store, self.downloader, self.settings, self._sleep = store, downloader, settings, sleep

    def _archive(self, reference: MediaReference, run_deadline: float) -> tuple[MediaReference, int]:
        """Return one terminal image reference and newly uploaded bytes, preserving errors."""

        result = dict(reference)
        deadline = min(run_deadline, time.monotonic() + self.settings.timeout_seconds)
        failure = "MEDIA_TIMEOUT"
        data: bytes | None = None
        mime = ""
        for attempt in range(self.settings.attempts):
            if time.monotonic() >= deadline:
                break
            try:
                if data is None:
                    data, mime = self.downloader.download(reference["original_url"], deadline, self.settings.max_bytes)
                digest = hashlib.sha256(data).hexdigest()
                key = "images/sha256/" + digest
                uploaded = self.store.put(key, data, mime, deadline)
                result.update(status="STORED", error_code=None, storage={
                    "bucket": self.store.bucket, "object_key": key, "sha256": digest,
                    "mime_type": mime, "size_bytes": len(data),
                    "stored_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                })
                return result, len(data) if uploaded else 0
            except MediaError as error:
                log_failure(error, stage="media", error_code=error.code, timeout_seconds=self.settings.timeout_seconds)
                failure = error.code
                if not error.retryable:
                    break
            except StorageError as error:
                log_failure(error, stage="media", error_code="MEDIA_STORAGE_FAILED", timeout_seconds=self.settings.timeout_seconds)
                failure = "MEDIA_STORAGE_FAILED"
                if not error.retryable:
                    break
            if attempt + 1 < self.settings.attempts:
                self._sleep(min(2 ** attempt, max(0, deadline - time.monotonic())))
        result.update(status="FAILED", error_code=failure, storage=None)
        return result, 0

    def archive(self, events: list[RawPostEvent], deadline: float) -> int:
        """Update independent image references in-place; return new object bytes uploaded."""

        references = [reference for event in events for reference in event["content"].get("media") or []]
        # One URL is downloaded once per batch; different items retain their own positions.
        unique = {reference["original_url"]: reference for reference in references}
        results = {}
        with ThreadPoolExecutor(max_workers=self.settings.workers, thread_name_prefix="media") as pool:
            futures = {url: pool.submit(copy_diagnostic_context().run, self._archive, reference, deadline) for url, reference in unique.items()}
            for url, future in futures.items():
                results[url] = future.result()
        for reference in references:
            stored, _ = results[reference["original_url"]]
            reference.update({key: stored[key] for key in ("status", "storage", "error_code")})
        return sum(size for _, size in results.values())


def archive_from_environment(*, configured: bool = False) -> MediaArchiver | None:
    """Construct an enabled archive adapter; leave legacy standalone tools URL-only."""

    enabled = os.getenv("MEDIA_ARCHIVE_ENABLED", "false").strip().lower()
    if enabled not in {"true", "false"}:
        raise ValueError("MEDIA_ARCHIVE_ENABLED must be true or false")
    if enabled == "false" and (not configured or not os.getenv("MEDIA_S3_BUCKET", "").strip()):
        return None
    settings = MediaSettings(workers=int(os.getenv("MEDIA_WORKERS", "4")),
                             max_bytes=int(os.getenv("MEDIA_MAX_BYTES", str(20 * 1024 * 1024))),
                             timeout_seconds=float(os.getenv("MEDIA_TIMEOUT_SECONDS", "120")))
    return MediaArchiver(S3ObjectStore(S3Settings.from_environment()), HTTPImageDownloader(), settings)
