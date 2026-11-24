"""Solve TikTok's verification challenges through a captcha-solving API (ADR-0023).

The API receives the challenge images and returns a geometric answer: a rotation angle, a horizontal
slide proportion or two points to click. This module reads the images from the page, asks the API,
and performs the drag or clicks with a pointer trajectory shaped like a hand movement. Two providers
are supported, each with its own protocol: SadCaptcha (JSON with base64 images, key in the query
string) and Euler Stream (multipart image upload, key in the ``x-api-key`` header).

Nothing here logs images, the API key or the request URL.
"""

import base64
import json
import logging
import math
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from enum import StrEnum
from typing import Callable, Protocol

from playwright.sync_api import Page
from scraper_shared.logging import log_event
from trend_contracts import Source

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

    @staticmethod
    def _image_type(data: bytes) -> tuple[str, str]:
        """Return the content type and file extension for the image's magic bytes.

        The provider validates uploads as images, so a generic octet-stream part is refused.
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

    @staticmethod
    def _image(b64: str) -> bytes:
        """Decode one base64 image read from the page, rejecting malformed input."""

        try:
            return base64.b64decode(b64, validate=True)
        except ValueError:
            raise CaptchaSolverError("Captcha image could not be decoded", code="CAPTCHA_IMAGE_UNREADABLE") from None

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
            data = self._image(b64)
            content_type, extension = self._image_type(data)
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


def visible(page: Page, selector: str, timeout_seconds: float = 0.25) -> bool:
    """Return whether the first match is visible within a short bounded wait."""

    try:
        page.locator(selector).first.wait_for(state="visible", timeout=timeout_seconds * 1000)
    except PlaywrightError:
        return False
    return True


def identify_captcha(page: Page) -> CaptchaKind | None:
    """Return the visible challenge layout, or None when no known layout is on the page."""

    for kind, layout in LAYOUTS.items():
        if visible(page, layout.identifier):
            return kind
    return None


def element_box(page: Page, selector: str) -> dict[str, float]:
    """Return the bounding box of a visible element or raise a solver error."""

    box = page.locator(selector).first.bounding_box()
    if not box or box["width"] <= 0:
        raise CaptchaSolverError("Captcha element has no layout box", code="CAPTCHA_LAYOUT_CHANGED")
    return box


def image_base64(page: Page, selector: str) -> str:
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
                    reached: Callable[[], bool] | None = None) -> None:
    """Press the slider handle, move along a planned human-like path and release it.

    @param page: Page that shows the challenge.
    @param slider: Selector of the drag handle.
    @param distance: Horizontal offset in CSS pixels.
    @param sampler: Bounded random source for jitter and pauses.
    @param reached: Optional early stop, checked after each move (the v2 puzzle reports the piece offset).
    """

    box = element_box(page, slider)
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


def translate_x(page: Page, selector: str) -> float:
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


def answer_challenge(page: Page, kind: CaptchaKind, api: CaptchaApi, sampler: DelaySampler) -> None:
    """Fetch one challenge's images, ask the API and perform the answer on the page."""

    layout = LAYOUTS[kind]
    if kind in (CaptchaKind.ROTATE_V1, CaptchaKind.ROTATE_V2):
        angle = api.rotate(image_base64(page, layout.first_image), image_base64(page, layout.second_image))
        travel = element_box(page, layout.slide_bar)["width"] - element_box(page, layout.slider)["width"]
        drag_horizontal(page, layout.slider, travel * angle / 360, sampler)
    elif kind in (CaptchaKind.PUZZLE_V1, CaptchaKind.PUZZLE_V2):
        proportion = api.puzzle(image_base64(page, layout.first_image), image_base64(page, layout.second_image))
        target = proportion * element_box(page, layout.first_image)["width"]
        reached = (lambda: translate_x(page, layout.moving_piece) >= target) if layout.moving_piece else None
        drag_horizontal(page, layout.slider, target, sampler, reached)
    else:
        first, second = api.shapes(image_base64(page, layout.first_image))
        box = element_box(page, layout.first_image)
        click_proportional(page, box, first, sampler)
        click_proportional(page, box, second, sampler)
        page.locator(layout.submit).first.click()


def solve_challenge(page: Page, api: CaptchaApi, budget: Deadline, attempts: int,
                    challenge_present: Callable[[], bool], sampler: DelaySampler = random_between) -> bool:
    """Try to clear the visible challenge, refreshing it between failed attempts.

    @param page: Page that currently shows a challenge.
    @param api: Solver API answering each challenge.
    @param budget: Collection deadline; every wait is bounded by it.
    @param attempts: Maximum number of answered challenges before giving up.
    @param challenge_present: Probe telling whether verification is still required.
    @param sampler: Bounded random source for pointer jitter and pauses.
    @returns: True once the challenge is gone, False when every attempt failed or the layout is unknown.
    @raises CrawlTimeoutError: When the collection budget expires while solving.
    """

    for attempt in range(1, attempts + 1):
        budget.remaining()
        kind = identify_captcha(page)
        if kind is None:
            if not challenge_present():
                return True
            log_event(LOGGER, logging.WARNING, "captcha_layout_unknown", source=Source.TIKTOK, error_code="CAPTCHA_LAYOUT_UNKNOWN")
            return False
        try:
            answer_challenge(page, kind, api, sampler)
        except (CaptchaSolverError, *PlaywrightError) as error:
            code = error.code if isinstance(error, CaptchaSolverError) else "CAPTCHA_PAGE_INTERACTION_FAILED"
            detail = error.provider_message if isinstance(error, CaptchaSolverError) else None
            LOGGER.warning("captcha_attempt_failed", extra={"source": Source.TIKTOK, "error_code": code,
                           "captcha_kind": kind.value, "attempt": attempt, "provider_message": detail})
            if isinstance(error, CaptchaSolverError) and code.startswith("CAPTCHA_API_HTTP_4"):
                return False  # A rejected key or quota will not succeed on retry.
        else:
            budget.wait(page, sampler(2.5, 4))
            if not challenge_present():
                LOGGER.info("captcha_solved", extra={"source": Source.TIKTOK, "captcha_kind": kind.value, "attempt": attempt})
                return True
            LOGGER.info("captcha_answer_rejected", extra={"source": Source.TIKTOK, "captcha_kind": kind.value, "attempt": attempt})
        layout = LAYOUTS[kind]
        if layout.refresh and visible(page, layout.refresh):
            page.locator(layout.refresh).first.click()
        budget.wait(page, sampler(1.5, 3))
    return not challenge_present()


def api_from_settings(settings: ScraperSettings) -> CaptchaApi | None:
    """Return the configured solver API client, or None when automated solving is off."""

    if settings.captcha_solver == "none":
        return None
    base_url = settings.captcha_api_url or DEFAULT_CAPTCHA_API_URLS[settings.captcha_solver]
    client = EulerStreamClient if settings.captcha_solver == "eulerstream" else SadCaptchaClient
    return client(base_url, settings.captcha_api_key, settings.captcha_api_timeout_seconds)
