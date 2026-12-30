"""Solve TikTok's verification challenges through a captcha-solving API (ADR-0023).

The API receives the challenge images and returns a geometric answer: a rotation angle, a horizontal
slide proportion or two points to click. This module reads the images from the page, asks the API,
and performs the drag or clicks with a pointer trajectory shaped like a hand movement. Three solvers
are supported: ``local`` answers rotate challenges inside the browser with a canvas edge match (no key,
no image leaves the machine); SadCaptcha (JSON with base64 images, key in the query string) and Euler
Stream (multipart image upload, key in the ``x-api-key`` header) are paid or rate-limited services.

Nothing here logs images, the API key or the request URL.
"""

import base64
import json
import logging
import math
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import StrEnum
from typing import Callable, Protocol

from playwright.sync_api import Frame, Page
from trend_contracts import Source

from tiktok_scraper.challenge_observation import (
    log_expired_challenge,
    log_unidentified_challenge,
)
from tiktok_scraper.config import DEFAULT_CAPTCHA_API_URLS, ScraperSettings
from tiktok_scraper.engine import PlaywrightError
from tiktok_scraper.errors import BrowserError
from tiktok_scraper.pacing import DelaySampler, random_between
from tiktok_scraper.timeouts import Deadline

LOGGER = logging.getLogger("scraper.tiktok")
MAX_API_RESPONSE_BYTES = 64 * 1024
# Providers sit behind Cloudflare, which refuses the default "Python-urllib" agent (error 1010).
API_USER_AGENT = "tiktok-scraper/1.0"
# Read an <img> source (often a blob: URL, which only the page itself can resolve) as base64.
FETCH_IMAGE_JS = """async source => {
  const blob = await (await fetch(source)).blob();
  return await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ''));
    reader.onerror = () => reject(new Error('image read failed'));
    reader.readAsDataURL(blob);
  });
}"""


class CaptchaSolverError(BrowserError):
    """Report a solver API or page interaction failure with a stable, payload-free code."""

    code = "CAPTCHA_SOLVER_FAILED"

    def __init__(self, message: str, *, code: str | None = None, provider_message: str | None = None) -> None:
        """Bind the stable code and, for rejected requests, the provider's short explanation.

        @param message: Safe exception message.
        @param code: Stable error code.
        @param provider_message: Bounded ``message`` text from the provider's error body, never a URL or key.
        """

        super().__init__(message, code=code)
        self.provider_message = provider_message


class CaptchaKind(StrEnum):
    """Name the challenge layouts TikTok's web client serves, in detection order."""

    ROTATE_V1 = "rotate_v1"
    ROTATE_V2 = "rotate_v2"
    PUZZLE_V1 = "puzzle_v1"
    PUZZLE_V2 = "puzzle_v2"
    SHAPES_V1 = "shapes_v1"
    SHAPES_V2 = "shapes_v2"


@dataclass(frozen=True, slots=True)
class CaptchaLayout:
    """Hold the selectors of one challenge layout; unused roles are empty strings."""

    identifier: str
    first_image: str
    second_image: str = ""
    slider: str = ""
    slide_bar: str = ""
    moving_piece: str = ""
    submit: str = ""
    refresh: str = ""
    # True when both rotate layers expose their CSS rotation, so the drag can stop on the real angle.
    rotation_tracked: bool = False


# Selectors of TikTok's secsdk challenge, v1 (.captcha-disable-scroll) and v2 (.captcha-verify-container).
LAYOUTS: dict[CaptchaKind, CaptchaLayout] = {
    CaptchaKind.ROTATE_V1: CaptchaLayout(
        identifier=".captcha-disable-scroll [data-testid=whirl-inner-img]",
        first_image="[data-testid=whirl-outer-img]", second_image="[data-testid=whirl-inner-img]",
        slider=".secsdk-captcha-drag-icon", slide_bar=".captcha_verify_slide--slidebar",
    ),
    CaptchaKind.ROTATE_V2: CaptchaLayout(
        identifier=".captcha-verify-container > div > div > div > img.cap-absolute",
        first_image=".captcha-verify-container > div > div > div > img:first-child",
        second_image=".captcha-verify-container > div > div > div > img.cap-absolute",
        slider=".captcha-verify-container div[draggable=true]",
        slide_bar=".captcha-verify-container > div > div > div.cap-w-full > div.cap-rounded-full",
        refresh="#captcha_refresh_button",
        rotation_tracked=True,
    ),
    CaptchaKind.PUZZLE_V1: CaptchaLayout(
        identifier=".captcha-disable-scroll img.captcha_verify_img_slide",
        first_image="#captcha-verify-image", second_image="img.captcha_verify_img_slide",
        slider=".secsdk-captcha-drag-icon",
    ),
    CaptchaKind.PUZZLE_V2: CaptchaLayout(
        identifier=".captcha-verify-container #captcha-verify-image",
        first_image="#captcha-verify-image", second_image=".captcha-verify-container .cap-absolute img",
        slider=".secsdk-captcha-drag-icon",
        moving_piece=".captcha-verify-container div[draggable=true]:has(img[draggable=false])",
        refresh="#captcha_refresh_button",
    ),
    CaptchaKind.SHAPES_V1: CaptchaLayout(
        identifier=".captcha-disable-scroll .verify-captcha-submit-button",
        first_image="#captcha-verify-image", submit=".verify-captcha-submit-button",
    ),
    CaptchaKind.SHAPES_V2: CaptchaLayout(
        identifier=".captcha-verify-container .cap-relative button.cap-w-full",
        first_image=".captcha-verify-container div.cap-relative img",
        submit=".captcha-verify-container .cap-relative button.cap-w-full",
        refresh="#captcha_refresh_button",
    ),
}


class CaptchaApi(Protocol):
    """Answer one challenge from its images; implementations raise CaptchaSolverError."""

    def rotate(self, outer_b64: str, inner_b64: str) -> float:
        """Return the clockwise rotation angle in degrees, 0 to 360."""

    def puzzle(self, puzzle_b64: str, piece_b64: str) -> float:
        """Return the gap position as a proportion of the puzzle image width, 0 to 1."""

    def shapes(self, image_b64: str) -> tuple[tuple[float, float], tuple[float, float]]:
        """Return the two matching points as proportions of the image width and height."""


Transport = Callable[[urllib.request.Request, float], bytes]


def provider_error_message(error: urllib.error.HTTPError) -> str | None:
    """Return the provider's bounded ``message`` (and validation detail) from an error body.

    Cloudflare errors arrive as plain text such as ``error code: 1010``; those are kept as is.

    @param error: HTTP error raised by urllib.
    @returns: At most 200 printable characters, or None when the body is empty or unreadable.
    """

    try:
        raw = error.read(MAX_API_RESPONSE_BYTES)
    except OSError:
        return None
    text = raw.decode("utf-8", "replace").strip()
    try:
        decoded = json.loads(text)
    except ValueError:
        decoded = None
    if isinstance(decoded, dict):
        parts = [str(decoded.get("message") or "")]
        if decoded.get("detail") is not None:
            parts.append(json.dumps(decoded["detail"], ensure_ascii=False))
        text = " ".join(part for part in parts if part)
    text = "".join(char for char in text if char.isprintable())[:200]
    return text or None


def urllib_transport(request: urllib.request.Request, timeout: float) -> bytes:
    """Send one request with the standard library and return a size-bounded body.

    @param request: Prepared POST request; it carries the API key (query or header) and is never logged.
    @param timeout: Socket timeout in seconds.
    @returns: Response body bytes.
    @raises CaptchaSolverError: On HTTP, network or oversized responses, without the URL.
    """

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https URL validated by settings
            body = response.read(MAX_API_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as error:
        raise CaptchaSolverError("Captcha solver API rejected the request", code=f"CAPTCHA_API_HTTP_{error.code}",
                                 provider_message=provider_error_message(error)) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise CaptchaSolverError("Captcha solver API is unreachable", code="CAPTCHA_API_UNREACHABLE") from None
    if len(body) > MAX_API_RESPONSE_BYTES:
        raise CaptchaSolverError("Captcha solver API response is too large", code="CAPTCHA_API_INVALID_RESPONSE")
    return body


def decode_answer(body: bytes) -> dict[str, object]:
    """Decode a provider response body into a JSON object.

    @param body: Raw response bytes.
    @returns: The decoded object.
    @raises CaptchaSolverError: When the body is not a JSON object.
    """

    try:
        decoded = json.loads(body)
    except ValueError:
        raise CaptchaSolverError("Captcha solver API returned invalid JSON", code="CAPTCHA_API_INVALID_RESPONSE") from None
    if not isinstance(decoded, dict):
        raise CaptchaSolverError("Captcha solver API returned invalid JSON", code="CAPTCHA_API_INVALID_RESPONSE")
    return decoded


def answer_number(payload: object, key: str, low: float, high: float) -> float:
    """Read one finite number inside its documented range or reject the answer.

    @param payload: Decoded answer object (anything else is rejected).
    @param key: Field holding the number.
    @param low: Smallest accepted value.
    @param high: Largest accepted value.
    @returns: The value as float.
    @raises CaptchaSolverError: When the field is missing, not a number or out of range.
    """

    value = payload.get(key) if isinstance(payload, dict) else None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or not low <= value <= high:
        raise CaptchaSolverError("Captcha solver API answer is missing or out of range", code="CAPTCHA_API_INVALID_RESPONSE")
    return float(value)


def require_https(base_url: str) -> str:
    """Return the base URL without a trailing slash, refusing anything but https."""

    if not base_url.startswith("https://"):
        raise ValueError("Captcha solver API must use https")
    return base_url.rstrip("/")


def decode_image(b64: str) -> bytes:
    """Decode one base64 image read from the page, rejecting malformed input.

    @param b64: Base64 body without a data-URL prefix.
    @returns: The image bytes.
    @raises CaptchaSolverError: CAPTCHA_IMAGE_UNREADABLE when the text is not base64.
    """

    try:
        return base64.b64decode(b64, validate=True)
    except ValueError:
        raise CaptchaSolverError("Captcha image could not be decoded", code="CAPTCHA_IMAGE_UNREADABLE") from None


def image_type(data: bytes) -> tuple[str, str]:
    """Return the content type and file extension for an image's magic bytes.

    @param data: Image bytes.
    @returns: ``(content type, extension)`` for PNG, JPEG, WebP or GIF.
    @raises CaptchaSolverError: CAPTCHA_IMAGE_UNREADABLE for any other format.
    """

    if data.startswith(b"\x89PNG"):
        return "image/png", "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif", "gif"
    raise CaptchaSolverError("Captcha image has an unsupported format", code="CAPTCHA_IMAGE_UNREADABLE")


class SadCaptchaClient:
    """Call the SadCaptcha v1 protocol over HTTPS."""

    def __init__(self, base_url: str, api_key: str, timeout_seconds: float,
                 transport: Transport = urllib_transport) -> None:
        """Bind the provider base URL (for example ``https://www.sadcaptcha.com/api/v1``) and key.

        @param base_url: Provider API root without a trailing slash.
        @param api_key: License key sent as the ``licenseKey`` query parameter.
        @param timeout_seconds: Per-request socket timeout.
        @param transport: Injectable sender, replaced in tests.
        """

        self._base_url = require_https(base_url)
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._transport = transport

    def _post(self, endpoint: str, payload: dict[str, str]) -> dict[str, object]:
        """POST one JSON payload and return the decoded object or raise a sanitized error."""

        request = urllib.request.Request(  # noqa: S310 - https enforced in __init__
            f"{self._base_url}/{endpoint}?{urllib.parse.urlencode({'licenseKey': self._api_key})}",
            data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": API_USER_AGENT},
        )
        return decode_answer(self._transport(request, self._timeout))

    def rotate(self, outer_b64: str, inner_b64: str) -> float:
        """Return the rotation angle for a whirl challenge."""

        answer = self._post("rotate", {"outerImageB64": outer_b64, "innerImageB64": inner_b64})
        return answer_number(answer, "angle", 0, 360)

    def puzzle(self, puzzle_b64: str, piece_b64: str) -> float:
        """Return the slide proportion for a jigsaw challenge."""

        answer = self._post("puzzle", {"puzzleImageB64": puzzle_b64, "pieceImageB64": piece_b64})
        return answer_number(answer, "slideXProportion", 0, 1)

    def shapes(self, image_b64: str) -> tuple[tuple[float, float], tuple[float, float]]:
        """Return the two points of a matching-3D-shapes challenge."""

        answer = self._post("shapes", {"imageB64": image_b64})
        return (
            (answer_number(answer, "pointOneProportionX", 0, 1), answer_number(answer, "pointOneProportionY", 0, 1)),
            (answer_number(answer, "pointTwoProportionX", 0, 1), answer_number(answer, "pointTwoProportionY", 0, 1)),
        )


class EulerStreamClient:
    """Call Euler Stream's TikTok captcha routes (``/tiktok/captchas/*``) over HTTPS.

    Requests upload the images as multipart files and authenticate with the ``x-api-key`` header;
    answers come wrapped as ``{"code": ..., "response": {...} | null}``.
    """

    def __init__(self, base_url: str, api_key: str, timeout_seconds: float,
                 transport: Transport = urllib_transport) -> None:
        """Bind the provider root (``https://tiktok.eulerstream.com``) and key.

        @param base_url: Provider API root without a trailing slash.
        @param api_key: API key sent in the ``x-api-key`` header.
        @param timeout_seconds: Per-request socket timeout.
        @param transport: Injectable sender, replaced in tests.
        """

        self._base_url = require_https(base_url)
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._transport = transport


    def _post(self, route: str, files: dict[str, str]) -> object:
        """Upload the named images to one route and return the ``response`` object of the answer.

        @param route: Route name under ``/tiktok/captchas``.
        @param files: Multipart field name to base64 image.
        @returns: The provider's ``response`` member.
        @raises CaptchaSolverError: On transport errors or when the provider returns no answer.
        """

        boundary = f"captcha-{secrets.token_hex(12)}"
        body = bytearray()
        for field_name, b64 in files.items():
            data = decode_image(b64)
            content_type, extension = image_type(data)
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; "
                     f"filename=\"{field_name}.{extension}\"\r\nContent-Type: {content_type}\r\n\r\n").encode()
            body += data + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        request = urllib.request.Request(  # noqa: S310 - https enforced in __init__
            f"{self._base_url}/tiktok/captchas/{route}", data=bytes(body), method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}", "Accept": "application/json",
                     "User-Agent": API_USER_AGENT, "x-api-key": self._api_key},
        )
        answer = decode_answer(self._transport(request, self._timeout))
        if answer.get("response") is None:
            raise CaptchaSolverError("Captcha solver API returned no answer", code="CAPTCHA_API_NO_ANSWER")
        return answer["response"]

    def rotate(self, outer_b64: str, inner_b64: str) -> float:
        """Return the rotation angle for a whirl challenge."""

        answer = self._post("whirl", {"outerImage": outer_b64, "innerImage": inner_b64})
        return answer_number(answer, "angle", 0, 360)

    def puzzle(self, puzzle_b64: str, piece_b64: str) -> float:
        """Return the slide proportion for a jigsaw challenge."""

        answer = self._post("puzzle", {"backgroundImage": puzzle_b64, "pieceImage": piece_b64})
        return answer_number(answer, "x", 0, 1)

    def shapes(self, image_b64: str) -> tuple[tuple[float, float], tuple[float, float]]:
        """Return the two points of a matching-3D-shapes challenge."""

        answer = self._post("shapes", {"shapesCaptchaImage": image_b64})
        first = answer.get("point_1") if isinstance(answer, dict) else None
        second = answer.get("point_2") if isinstance(answer, dict) else None
        return (
            (answer_number(first, "x", 0, 1), answer_number(first, "y", 0, 1)),
            (answer_number(second, "x", 0, 1), answer_number(second, "y", 0, 1)),
        )


# Match the inner disc's edge band against the ring's hole edge band at every whole degree, inside the
# page (canvas only, no dependency). Rotating the disc clockwise by A moves its sample at degree d to
# d + A; the best A is the relative clockwise turn that makes the picture continuous across the seam.
WHIRL_ESTIMATE_JS = """async ({outer, inner, ringPx, discPx}) => {
  const load = source => new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error('captcha image load failed'));
    image.src = source;
  });
  const band = (image, size, radii) => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = size;
    const context = canvas.getContext('2d');
    context.imageSmoothingQuality = 'high';
    context.drawImage(image, 0, 0, size, size);
    const pixels = context.getImageData(0, 0, size, size).data;
    const centre = (size - 1) / 2;
    const values = new Float64Array(360 * 3);
    for (let degree = 0; degree < 360; degree++) {
      const radians = degree * Math.PI / 180;
      for (const radius of radii) {
        const x = Math.round(centre + radius * Math.sin(radians));
        const y = Math.round(centre - radius * Math.cos(radians));
        const index = (y * size + x) * 4;
        for (let channel = 0; channel < 3; channel++) values[degree * 3 + channel] += pixels[index + channel] / radii.length;
      }
    }
    return values;
  };
  const [outerImage, innerImage] = await Promise.all([load(outer), load(inner)]);
  const hole = discPx / 2;
  const ring = band(outerImage, ringPx, [hole + 2, hole + 3, hole + 4]);
  const disc = band(innerImage, discPx, [hole - 2, hole - 3, hole - 4]);
  const scores = [];
  for (let angle = 0; angle < 360; angle++) {
    let total = 0;
    for (let degree = 0; degree < 360; degree++) {
      const source = ((degree - angle) % 360 + 360) % 360;
      for (let channel = 0; channel < 3; channel++) total += Math.abs(disc[source * 3 + channel] - ring[degree * 3 + channel]);
    }
    scores.push(total / 1080);
  }
  const best = scores.indexOf(Math.min(...scores));
  const sorted = [...scores].sort((left, right) => left - right);
  return {angle: best, score: scores[best], median: sorted[180]};
}"""
# A best match this close to a typical misaligned score means the edge carries no usable signal.
LOCAL_CONFIDENCE_RATIO = 0.8


class InPageSolver:
    """Answer rotate challenges in the browser itself; other kinds are left to a human.

    Measured on TikTok's rotate v2 (24-25/11/2026): Euler Stream answered 7, 0 and 0 degrees where the
    edge match found clear optima, and only the edge-matched answers were accepted.
    """

    def __init__(self, page: Page, layout_sizes: Callable[[], tuple[float, float]]) -> None:
        """Bind the page that renders the challenge.

        @param page: Page whose canvas runs the estimate.
        @param layout_sizes: Returns the rendered (ring, disc) widths of the visible challenge.
        """

        self._page = page
        self._layout_sizes = layout_sizes

    def with_sizes(self, layout_sizes: Callable[[], tuple[float, float]]) -> "InPageSolver":
        """Return a solver that measures the challenge already located by the caller.

        Re-locating the layout to measure it can miss on a slow page and fail an attempt the caller
        could answer, so the caller binds the sizes of the layout it found.

        @param layout_sizes: Returns the rendered (ring, disc) widths of the located challenge.
        @returns: A solver for the same page using ``layout_sizes``.
        """

        return InPageSolver(self._page, layout_sizes)

    @staticmethod
    def _data_url(b64: str) -> str:
        """Wrap a base64 image read from the page as a data URL of its real type."""

        content_type, _ = image_type(decode_image(b64))
        return f"data:{content_type};base64,{b64}"

    def rotate(self, outer_b64: str, inner_b64: str) -> float:
        """Return the relative clockwise angle that aligns the disc with the ring.

        @raises CaptchaSolverError: CAPTCHA_LOCAL_LOW_CONFIDENCE when no angle stands out.
        """

        ring_px, disc_px = self._layout_sizes()
        estimate = self._page.evaluate(WHIRL_ESTIMATE_JS, {
            "outer": self._data_url(outer_b64), "inner": self._data_url(inner_b64),
            "ringPx": round(ring_px), "discPx": round(disc_px),
        })
        if not estimate["median"] or estimate["score"] >= LOCAL_CONFIDENCE_RATIO * estimate["median"]:
            raise CaptchaSolverError("Local rotate estimate has no clear optimum", code="CAPTCHA_LOCAL_LOW_CONFIDENCE")
        return float(estimate["angle"])

    def puzzle(self, puzzle_b64: str, piece_b64: str) -> float:
        """Puzzle challenges are not solved locally."""

        raise CaptchaSolverError("Local solver does not handle puzzle challenges", code="CAPTCHA_KIND_UNSUPPORTED")

    def shapes(self, image_b64: str) -> tuple[tuple[float, float], tuple[float, float]]:
        """Shapes challenges are not solved locally."""

        raise CaptchaSolverError("Local solver does not handle shapes challenges", code="CAPTCHA_KIND_UNSUPPORTED")


def visible(page: Page | Frame, selector: str, timeout_seconds: float = 0.25) -> bool:
    """Return whether the first match is visible within a short bounded wait."""

    try:
        page.locator(selector).first.wait_for(state="visible", timeout=timeout_seconds * 1000)
    except PlaywrightError:
        return False
    return True


# Any element of a scope that the challenge renders into; used to skip frames without a challenge cheaply.
KNOWN_LAYOUTS_SELECTOR = ", ".join(layout.identifier for layout in LAYOUTS.values())
# How long a detected challenge may keep loading before its layout is declared unknown. The challenge
# container (and its text) appears before the rotate images finish rendering; on a loaded host the gap
# was observed above the old single 250 ms probe per layout (04/12/2026), and at 8.75 s in production on
# 05/12/2026, so the wait leaves about twice that much headroom.
LAYOUT_SETTLE_SECONDS = 20.0
LAYOUT_SETTLE_POLL_SECONDS = 0.5

# A Page or one of its child Frames: both expose locator() and evaluate() with the same semantics.
Scope = Page | Frame


def challenge_scopes(page: Page) -> list[Scope]:
    """Return the page itself followed by its child frames, where TikTok may render the challenge.

    @param page: Page that shows (or may show) a challenge.
    @returns: Main page first, then every attached non-main frame.
    """

    scopes: list[Scope] = [page]
    try:
        main = page.main_frame
        scopes.extend(frame for frame in page.frames if frame is not main and not frame.is_detached())
    except PlaywrightError:
        # A frame list that cannot be read leaves the main page, which the solver always covered.
        pass
    return scopes


def locate_captcha(page: Page) -> tuple[CaptchaKind, Scope] | None:
    """Find the visible challenge layout in the page or any child frame.

    @param page: Page that shows (or may show) a challenge.
    @returns: The layout kind and the scope (page or frame) holding it, or None when no known layout is visible.
    """

    for scope in challenge_scopes(page):
        if not visible(scope, KNOWN_LAYOUTS_SELECTOR):
            continue
        for kind, layout in LAYOUTS.items():
            if visible(scope, layout.identifier):
                return kind, scope
    return None


def identify_captcha(page: Page) -> CaptchaKind | None:
    """Return the visible challenge layout, or None when no known layout is on the page or its frames."""

    found = locate_captcha(page)
    return found[0] if found else None


def settle_captcha(page: Page, budget: Deadline, settle_seconds: float,
                   challenge_present: Callable[[], bool]) -> tuple[CaptchaKind, Scope] | None:
    """Wait for a detected challenge to render a known layout, bounded by ``settle_seconds`` and the budget.

    @param page: Page that currently shows a challenge.
    @param budget: Collection deadline; every wait is bounded by it.
    @param settle_seconds: Longest time to keep looking for a known layout.
    @param challenge_present: Probe telling whether verification is still required.
    @returns: The located layout, or None when none appeared in time, the challenge went away or it expired.
    @raises CrawlTimeoutError: When the collection budget expires while waiting.
    """

    started = time.monotonic()
    while True:
        found = locate_captcha(page)
        if found is not None:
            waited = time.monotonic() - started
            if waited >= LAYOUT_SETTLE_POLL_SECONDS:
                # Evidence for the render race: how long the layout took to become identifiable.
                LOGGER.info("captcha_layout_settled", extra={"source": Source.TIKTOK, "captcha_kind": found[0].value,
                            "settle_seconds": round(waited, 2), "in_frame": found[1] is not page})
            return found
        waited = time.monotonic() - started
        remaining = settle_seconds - waited
        reason = None
        if remaining <= 0:
            reason = "CAPTCHA_SETTLE_TIMED_OUT"
        elif not challenge_present():
            reason = "CAPTCHA_NOT_VISIBLE"
        else:
            panel = find_empty_panel(page)
            if panel is not None and panel[1]:
                reason = "CAPTCHA_PANEL_EXPIRED"  # An expired panel never renders a layout.
        if reason is not None:
            LOGGER.info("captcha_settle_ended", extra={"source": Source.TIKTOK, "settle_seconds": round(waited, 2),
                        "error_code": reason})
            return None
        budget.wait(page, min(LAYOUT_SETTLE_POLL_SECONDS, remaining))


# TikTok's challenge panel after its time ran out: a message and the refresh and close buttons, but nothing
# to answer. The Vietnamese wording has not been observed yet, so an empty panel is also recognised without
# its text, only later: a panel that is still loading looks the same until its images arrive.
EXPIRED_PHRASES = ("verification timed out", "please close this window", "hết thời gian", "hết hạn", "quá thời gian")
EXPIRED_PANEL_JS = """(root, phrases) => {
  const panels = [...root.querySelectorAll('.captcha-verify-container, [id^="captcha-verify-container"]')]
    .filter(node => node.checkVisibility() && !node.querySelector('img, canvas, iframe'));
  if (!panels.length) return null;
  const text = panels.map(node => node.innerText).join(' ').toLowerCase();
  return phrases.some(phrase => text.includes(phrase)) ? 'expired' : 'empty';
}"""
PANEL_REFRESH_BUTTON = "#captcha_refresh_button"
PANEL_CLOSE_BUTTON = "#captcha_close_button"
# Rounds of refreshing, then closing and reloading, before an expired panel is given up.
EXPIRED_MAX_ROUNDS = 2
# How long a refreshed panel or reloaded page may take to show a new challenge.
REOPEN_SETTLE_SECONDS = 8.0


def find_empty_panel(page: Page) -> tuple[Scope, bool] | None:
    """Find a visible challenge panel that holds nothing to answer.

    @param page: Page that shows a challenge.
    @returns: The page or frame holding the panel and whether its text says that it expired, or None.
    """

    for scope in challenge_scopes(page):
        try:
            state = scope.locator("html").evaluate(EXPIRED_PANEL_JS, list(EXPIRED_PHRASES), timeout=1000)
        except PlaywrightError:
            # A frame that went away or a page still navigating shows no panel that could be handled.
            continue
        if state in ("expired", "empty"):
            return scope, state == "expired"
    return None


def click_panel_button(scope: Scope, selector: str) -> None:
    """Click a button of the challenge panel when it is there; a button that cannot be clicked is skipped."""

    if not visible(scope, selector):
        return
    try:
        scope.locator(selector).first.click(timeout=3000)
    except PlaywrightError as error:
        LOGGER.info("captcha_panel_button_failed", extra={"source": Source.TIKTOK, "error_code": type(error).__name__[:80]})


def reopen_expired(page: Page, budget: Deadline, challenge_present: Callable[[], bool],
                   reload: Callable[[], None], sampler: DelaySampler) -> bool:
    """Get a fresh challenge in place of an expired panel, in the order that worked by hand (27/12/2026).

    The panel's refresh button comes first. When the panel stays expired it is closed and the page reloaded.
    Closing alone proves nothing: the page still waits for a verification that no longer shows.

    @param page: Page that shows the expired panel.
    @param budget: Collection deadline; every wait is bounded by it.
    @param challenge_present: Probe telling whether verification is still required.
    @param reload: Loads the page again; its navigation errors propagate.
    @param sampler: Bounded random source for the pauses.
    @returns: True when a challenge can be answered again or the reloaded page asks for none.
    @raises CrawlTimeoutError: When the collection budget expires.
    """

    panel = find_empty_panel(page)
    if panel is not None:
        click_panel_button(panel[0], PANEL_REFRESH_BUTTON)
        budget.wait(page, sampler(1.5, 3))
        if settle_captcha(page, budget, REOPEN_SETTLE_SECONDS, challenge_present) is not None:
            return True
        panel = find_empty_panel(page)
    if panel is not None:
        click_panel_button(panel[0], PANEL_CLOSE_BUTTON)
        budget.wait(page, sampler(0.8, 1.6))
    reload()
    # The challenge script runs after the document, so a page without a challenge is not proven clear at once.
    budget.wait(page, sampler(2.5, 4))
    return not challenge_present() or settle_captcha(page, budget, REOPEN_SETTLE_SECONDS, challenge_present) is not None \
        or not challenge_present()


def element_box(page: Scope, selector: str) -> dict[str, float]:
    """Return the bounding box of a visible element or raise a solver error."""

    box = page.locator(selector).first.bounding_box()
    if not box or box["width"] <= 0:
        raise CaptchaSolverError("Captcha element has no layout box", code="CAPTCHA_LAYOUT_CHANGED")
    return box


def image_base64(page: Scope, selector: str) -> str:
    """Read the image behind ``selector`` from inside the page and return its base64 bytes."""

    source = page.locator(selector).first.get_attribute("src")
    if not source:
        raise CaptchaSolverError("Captcha image has no source", code="CAPTCHA_LAYOUT_CHANGED")
    data = page.evaluate(FETCH_IMAGE_JS, source)
    if not isinstance(data, str) or not data:
        raise CaptchaSolverError("Captcha image could not be read", code="CAPTCHA_LAYOUT_CHANGED")
    return data


def ease_out(progress: float) -> float:
    """Map linear progress to a decelerating hand movement (fast start, slow finish)."""

    return 1 - (1 - progress) ** 3


def drag_path(distance: float, sampler: DelaySampler) -> list[tuple[float, float, float]]:
    """Plan a horizontal drag as (dx, dy, pause_ms) steps that overshoot slightly and settle back.

    A constant-speed, perfectly straight drag is the clearest bot tell of slider challenges, so the
    path decelerates, wobbles a few pixels vertically and corrects a small overshoot at the end.

    @param distance: Target horizontal offset in CSS pixels, at least 0.
    @param sampler: Bounded random source, injected for deterministic tests.
    @returns: Absolute offsets from the start point with the pause after each move.
    """

    overshoot = sample_or_zero(distance, sampler, 2, 6)
    steps = max(12, int(sampler(22, 34)))
    path = []
    for index in range(1, steps + 1):
        progress = index / steps
        path.append((ease_out(progress) * (distance + overshoot), sampler(-1.5, 1.5), sampler(8, 22)))
    for index in range(1, 4):
        path.append((distance + overshoot * (1 - index / 3), sampler(-0.8, 0.8), sampler(25, 60)))
    path[-1] = (distance, 0.0, sampler(80, 160))
    return path


def sample_or_zero(distance: float, sampler: DelaySampler, low: float, high: float) -> float:
    """Return a small overshoot only when the drag is long enough to carry one."""

    return sampler(low, high) if distance > high * 2 else 0.0


def drag_horizontal(page: Page, slider: str, distance: float, sampler: DelaySampler,
                    reached: Callable[[], bool] | None = None, scope: Scope | None = None) -> None:
    """Press the slider handle, move along a planned human-like path and release it.

    @param page: Page whose mouse performs the drag.
    @param slider: Selector of the drag handle.
    @param distance: Horizontal offset in CSS pixels.
    @param sampler: Bounded random source for jitter and pauses.
    @param reached: Optional early stop, checked after each move (the v2 puzzle reports the piece offset).
    @param scope: Page or frame holding the slider; defaults to ``page``. Boxes are main-viewport coordinates.
    """

    box = element_box(scope or page, slider)
    start_x = box["x"] + box["width"] / 2 + sampler(-3, 3)
    start_y = box["y"] + box["height"] / 2 + sampler(-3, 3)
    page.mouse.move(start_x - sampler(20, 60), start_y + sampler(-15, 15), steps=int(sampler(5, 12)))
    page.mouse.move(start_x, start_y, steps=int(sampler(3, 6)))
    page.wait_for_timeout(sampler(90, 220))
    page.mouse.down()
    for dx, dy, pause in drag_path(distance, sampler):
        page.mouse.move(start_x + dx, start_y + dy)
        page.wait_for_timeout(pause)
        if reached is not None and reached():
            break
    page.mouse.up()


ROTATION_JS = """element => {
  const matrix = new DOMMatrix(getComputedStyle(element).transform);
  return (Math.atan2(matrix.b, matrix.a) * 180 / Math.PI + 360) % 360;
}"""
# Extra drag allowance past the computed offset: TikTok's handle ignores the first few pixels, and the
# rotation feedback stops the drag on the real angle anyway.
ROTATION_SLACK_PX = 12


def relative_rotation(page: Scope, layout: CaptchaLayout) -> float:
    """Return how far the disc has turned clockwise relative to the ring, 0 to 360 degrees.

    Rotate v2 turns both layers in opposite directions, so the slider's angle is inner minus outer.
    """

    inner = page.locator(layout.second_image).first.evaluate(ROTATION_JS)
    outer = page.locator(layout.first_image).first.evaluate(ROTATION_JS)
    return (inner - outer) % 360


def rotation_reached(page: Scope, layout: CaptchaLayout, angle: float) -> Callable[[], bool]:
    """Build the drag's stop check: the relative rotation has moved and reached ``angle``."""

    def reached() -> bool:
        """Report whether the visible rotation sits within 30 degrees past the answer."""

        relative = relative_rotation(page, layout)
        return relative >= 1 and (relative - angle) % 360 < 30

    return reached


def translate_x(page: Scope, selector: str) -> float:
    """Return the CSS translateX of an element's inline style, 0 when absent."""

    style = page.locator(selector).first.get_attribute("style") or ""
    match = re.search(r"translateX\((-?\d+(?:\.\d+)?)px\)", style)
    return float(match[1]) if match else 0.0


def click_proportional(page: Page, box: dict[str, float], point: tuple[float, float], sampler: DelaySampler) -> None:
    """Move to and click a point given as proportions of an element box."""

    x = box["x"] + point[0] * box["width"]
    y = box["y"] + point[1] * box["height"]
    page.mouse.move(x, y, steps=int(sampler(8, 18)))
    page.wait_for_timeout(sampler(120, 300))
    page.mouse.down()
    page.wait_for_timeout(sampler(40, 110))
    page.mouse.up()
    page.wait_for_timeout(sampler(250, 600))


def answer_challenge(page: Page, kind: CaptchaKind, api: CaptchaApi, sampler: DelaySampler,
                     scope: Scope | None = None) -> None:
    """Fetch one challenge's images, ask the API and perform the answer on the page.

    @param page: Page whose mouse performs the answer.
    @param kind: Located challenge layout.
    @param api: Solver answering the challenge.
    @param sampler: Bounded random source for pointer jitter and pauses.
    @param scope: Page or frame holding the challenge; defaults to ``page``.
    """

    layout = LAYOUTS[kind]
    scope = scope or page
    if kind in (CaptchaKind.ROTATE_V1, CaptchaKind.ROTATE_V2):
        if isinstance(api, InPageSolver):
            api = api.with_sizes(lambda: (element_box(scope, layout.first_image)["width"],
                                          element_box(scope, layout.second_image)["width"]))
        angle = api.rotate(image_base64(scope, layout.first_image), image_base64(scope, layout.second_image))
        travel = element_box(scope, layout.slide_bar)["width"] - element_box(scope, layout.slider)["width"]
        if layout.rotation_tracked:
            drag_horizontal(page, layout.slider, travel * angle / 360 + ROTATION_SLACK_PX, sampler,
                            rotation_reached(scope, layout, angle), scope)
        else:
            drag_horizontal(page, layout.slider, travel * angle / 360, sampler, scope=scope)
    elif kind in (CaptchaKind.PUZZLE_V1, CaptchaKind.PUZZLE_V2):
        proportion = api.puzzle(image_base64(scope, layout.first_image), image_base64(scope, layout.second_image))
        target = proportion * element_box(scope, layout.first_image)["width"]
        reached = (lambda: translate_x(scope, layout.moving_piece) >= target) if layout.moving_piece else None
        drag_horizontal(page, layout.slider, target, sampler, reached, scope)
    else:
        first, second = api.shapes(image_base64(scope, layout.first_image))
        box = element_box(scope, layout.first_image)
        click_proportional(page, box, first, sampler)
        click_proportional(page, box, second, sampler)
        scope.locator(layout.submit).first.click()


def solve_challenge(page: Page, api: CaptchaApi, budget: Deadline, attempts: int,
                    challenge_present: Callable[[], bool], sampler: DelaySampler = random_between,
                    settle_seconds: float | None = None, reload: Callable[[], None] | None = None,
                    reload_rounds: int = 0) -> bool:
    """Try to clear the visible challenge, refreshing it between failed attempts.

    A panel that expired is opened again up to ``EXPIRED_MAX_ROUNDS`` times, without using up attempts. A
    challenge that seemed to go away while it was rendering is looked for again within the same settle time.

    @param page: Page that currently shows a challenge.
    @param api: Solver API answering each challenge.
    @param budget: Collection deadline; every wait is bounded by it.
    @param attempts: Maximum number of answered challenges before giving up.
    @param challenge_present: Probe telling whether verification is still required.
    @param sampler: Bounded random source for pointer jitter and pauses.
    @param settle_seconds: Longest wait for a detected challenge to render a known layout, per attempt;
        None uses ``LAYOUT_SETTLE_SECONDS``.
    @param reload: Loads the page again to replace an expired panel or a challenge whose attempts all failed;
        None leaves both alone.
    @param reload_rounds: Times a challenge whose attempts all failed is replaced by reloading the page. Every
        round grants ``attempts`` new answers.
    @returns: True once the challenge is gone, False when every attempt failed or the layout is unknown.
    @raises CrawlTimeoutError: When the collection budget expires while solving.
    """

    settle = LAYOUT_SETTLE_SECONDS if settle_seconds is None else settle_seconds
    attempt = 1
    expired_rounds = 0
    reloads = 0
    settle_until = time.monotonic() + settle
    while True:
        if attempt > attempts:
            if not challenge_present():
                return True
            if reload is None or reloads >= reload_rounds:
                return False
            reloads += 1
            LOGGER.info("captcha_page_reloaded", extra={"source": Source.TIKTOK, "attempt": reloads})
            reload()
            # The challenge script runs after the document, so a page without a challenge is not proven clear at once.
            budget.wait(page, sampler(2.5, 4))
            attempt = 1
            settle_until = time.monotonic() + settle
        budget.remaining()
        found = settle_captcha(page, budget, max(0.0, settle_until - time.monotonic()), challenge_present)
        if found is None:
            if not challenge_present():
                return True
            panel = find_empty_panel(page)
            if panel is not None:
                log_expired_challenge(panel[1], expired_rounds)
                reopened = False
                while reload is not None and not reopened and expired_rounds < EXPIRED_MAX_ROUNDS:
                    expired_rounds += 1
                    reopened = reopen_expired(page, budget, challenge_present, reload, sampler)
                if not reopened:
                    return False
                LOGGER.info("captcha_reopened", extra={"source": Source.TIKTOK, "attempt": expired_rounds})
                settle_until = time.monotonic() + settle
                continue
            if time.monotonic() < settle_until:
                # One probe missed the challenge while it was rendering, yet it is still there.
                budget.wait(page, LAYOUT_SETTLE_POLL_SECONDS)
                continue
            log_unidentified_challenge(page, tuple(layout.identifier for layout in LAYOUTS.values()),
                                       challenge_scopes(page)[1:])
            return False
        kind, scope = found
        in_frame = scope is not page
        try:
            answer_challenge(page, kind, api, sampler, scope)
        except (CaptchaSolverError, *PlaywrightError) as error:
            code = error.code if isinstance(error, CaptchaSolverError) else "CAPTCHA_PAGE_INTERACTION_FAILED"
            detail = error.provider_message if isinstance(error, CaptchaSolverError) else None
            LOGGER.warning("captcha_attempt_failed", extra={"source": Source.TIKTOK, "error_code": code,
                           "captcha_kind": kind.value, "attempt": attempt, "provider_message": detail,
                           "in_frame": in_frame})
            if isinstance(error, CaptchaSolverError) and code.startswith("CAPTCHA_API_HTTP_4"):
                return False  # A rejected key or quota will not succeed on retry.
        else:
            budget.wait(page, sampler(2.5, 4))
            if not challenge_present():
                LOGGER.info("captcha_solved", extra={"source": Source.TIKTOK, "captcha_kind": kind.value,
                            "attempt": attempt, "in_frame": in_frame})
                return True
            LOGGER.info("captcha_answer_rejected", extra={"source": Source.TIKTOK, "captcha_kind": kind.value,
                        "attempt": attempt, "in_frame": in_frame})
        layout = LAYOUTS[kind]
        if layout.refresh and visible(scope, layout.refresh):
            scope.locator(layout.refresh).first.click()
        budget.wait(page, sampler(1.5, 3))
        attempt += 1
        settle_until = time.monotonic() + settle


def rotate_sizes(page: Page) -> tuple[float, float]:
    """Return the rendered widths of the visible rotate challenge's ring and disc, in the page or a frame."""

    found = locate_captcha(page)
    if found is None or found[0] not in (CaptchaKind.ROTATE_V1, CaptchaKind.ROTATE_V2):
        raise CaptchaSolverError("No rotate challenge is visible", code="CAPTCHA_KIND_UNSUPPORTED")
    kind, scope = found
    layout = LAYOUTS[kind]
    return element_box(scope, layout.first_image)["width"], element_box(scope, layout.second_image)["width"]


def api_from_settings(settings: ScraperSettings, page: Page) -> CaptchaApi | None:
    """Return the configured solver for ``page``, or None when automated solving is off.

    @param settings: Solver choice, provider URL, key and timeout.
    @param page: Page showing the challenge; the local solver computes inside it.
    """

    if settings.captcha_solver == "none":
        return None
    if settings.captcha_solver == "local":
        return InPageSolver(page, lambda: rotate_sizes(page))
    base_url = settings.captcha_api_url or DEFAULT_CAPTCHA_API_URLS[settings.captcha_solver]
    client = EulerStreamClient if settings.captcha_solver == "eulerstream" else SadCaptchaClient
    return client(base_url, settings.captcha_api_key, settings.captcha_api_timeout_seconds)
