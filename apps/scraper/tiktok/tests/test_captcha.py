"""Exercise the CAPTCHA solver client and page interaction without contacting TikTok or a provider."""

import base64
import html
import io
import json
import logging
import os
import subprocess
import sys
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

from patchright.sync_api import sync_playwright as patchright_sync_playwright
from playwright.sync_api import sync_playwright
from scraper_shared.logging import JsonFormatter
from tiktok_scraper.browser import check_page_access
from tiktok_scraper.captcha import (
    CaptchaKind,
    CaptchaSolverError,
    EulerStreamClient,
    InPageSolver,
    SadCaptchaClient,
    api_from_settings,
    drag_path,
    identify_captcha,
    provider_error_message,
    solve_challenge,
    urllib_transport,
    visible,
)
from tiktok_scraper.config import ScraperSettings, load_settings
from tiktok_scraper.errors import ChallengeRequiredError
from tiktok_scraper.timeouts import Deadline

PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
IMAGE = f"data:image/png;base64,{PIXEL}"
GOOGLE_CHROME = "/opt/google/chrome/chrome"


def low(minimum: float, maximum: float) -> float:
    """Deterministic sampler: always the interval's lower bound, keeping fixture waits short."""

    return minimum


class FakeApi:
    """Return fixed answers and record which images each endpoint received."""

    def __init__(self, angle: float = 90, proportion: float = 0.5,
                 points: tuple[tuple[float, float], tuple[float, float]] = ((0.25, 0.25), (0.75, 0.75)),
                 error: CaptchaSolverError | None = None) -> None:
        """Bind the answers, or an error every call raises."""

        self.angle, self.proportion, self.points, self.error = angle, proportion, points, error
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    def _record(self, name: str, *images: str) -> None:
        """Remember one call and raise the configured error, if any."""

        self.calls.append((name, images))
        if self.error is not None:
            raise self.error

    def rotate(self, outer_b64: str, inner_b64: str) -> float:
        """Answer a whirl challenge."""

        self._record("rotate", outer_b64, inner_b64)
        return self.angle

    def puzzle(self, puzzle_b64: str, piece_b64: str) -> float:
        """Answer a jigsaw challenge."""

        self._record("puzzle", puzzle_b64, piece_b64)
        return self.proportion

    def shapes(self, image_b64: str) -> tuple[tuple[float, float], tuple[float, float]]:
        """Answer a 3D-shapes challenge."""

        self._record("shapes", image_b64)
        return self.points


class SadCaptchaClientTests(unittest.TestCase):
    """Check the wire protocol, answer validation and error sanitizing."""

    def client(self, body: Any, captured: list[Any] | None = None) -> SadCaptchaClient:
        """Build a client whose transport records the request and returns ``body``."""

        def transport(request, timeout):
            """Record the outgoing request and reply with the fixed body."""

            if captured is not None:
                captured.append((request, timeout))
            return body if isinstance(body, bytes) else json.dumps(body).encode()

        return SadCaptchaClient("https://www.sadcaptcha.com/api/v1/", "secret-key", 7, transport)

    def test_each_endpoint_sends_protocol_fields_and_parses_answers(self) -> None:
        """Use SadCaptcha v1 paths, licenseKey and field names."""

        captured: list[Any] = []
        self.assertEqual(self.client({"angle": 123}, captured).rotate("O", "I"), 123)
        self.assertEqual(self.client({"slideXProportion": 0.42}, captured).puzzle("P", "Q"), 0.42)
        points = {"pointOneProportionX": 0.1, "pointOneProportionY": 0.2, "pointTwoProportionX": 0.3, "pointTwoProportionY": 0.4}
        self.assertEqual(self.client(points, captured).shapes("S"), ((0.1, 0.2), (0.3, 0.4)))
        urls = [request.full_url for request, _ in captured]
        self.assertEqual(urls, [f"https://www.sadcaptcha.com/api/v1/{name}?licenseKey=secret-key" for name in ("rotate", "puzzle", "shapes")])
        bodies = [json.loads(request.data) for request, _ in captured]
        self.assertEqual(bodies, [{"outerImageB64": "O", "innerImageB64": "I"},
                                  {"puzzleImageB64": "P", "pieceImageB64": "Q"}, {"imageB64": "S"}])
        self.assertTrue(all(request.get_method() == "POST" and timeout == 7 for request, timeout in captured))
        self.assertTrue(all(request.get_header("User-agent") == "tiktok-scraper/1.0" for request, _ in captured))

    def test_invalid_answers_are_rejected(self) -> None:
        """Refuse missing, boolean, out-of-range, non-object and non-JSON answers."""

        for body, call in (({}, "rotate"), ({"angle": 400}, "rotate"), ({"angle": True}, "rotate"),
                           ({"slideXProportion": 1.5}, "puzzle"), ([1], "rotate"), (b"<html>", "puzzle")):
            with self.subTest(body=body):
                client = self.client(body)
                with self.assertRaises(CaptchaSolverError) as raised:
                    client.rotate("a", "b") if call == "rotate" else client.puzzle("a", "b")
                self.assertEqual(raised.exception.code, "CAPTCHA_API_INVALID_RESPONSE")

    def test_https_is_required(self) -> None:
        """Never send the license key over plain HTTP."""

        with self.assertRaises(ValueError):
            SadCaptchaClient("http://www.sadcaptcha.com/api/v1", "k", 5)

    def test_transport_errors_hide_the_url_and_key(self) -> None:
        """Map HTTP and network failures to stable codes without echoing the key-bearing URL."""

        request = MagicMock()
        http_error = urllib.error.HTTPError("https://x/?licenseKey=secret-key", 402, "Payment Required", None, None)
        for failure, code in ((http_error, "CAPTCHA_API_HTTP_402"), (urllib.error.URLError("down"), "CAPTCHA_API_UNREACHABLE"),
                              (TimeoutError(), "CAPTCHA_API_UNREACHABLE")):
            with self.subTest(code=code), patch("urllib.request.urlopen", side_effect=failure):
                with self.assertRaises(CaptchaSolverError) as raised:
                    urllib_transport(request, 5)
                self.assertEqual(raised.exception.code, code)
                self.assertNotIn("secret-key", str(raised.exception))
                self.assertIsNone(raised.exception.__cause__)

    def test_rejections_keep_a_bounded_provider_message(self) -> None:
        """Surface the provider's message and validation detail, or Cloudflare's plain text, capped at 200."""

        def http_error(body: bytes) -> urllib.error.HTTPError:
            """Build an HTTP 400 whose body is ``body``."""

            return urllib.error.HTTPError("https://x/", 400, "Bad Request", None, io.BytesIO(body))

        detail = json.dumps({"code": 400, "message": "Invalid image", "detail": {"outerImage": {"message": "bad"}}}).encode()
        self.assertEqual(provider_error_message(http_error(detail)), 'Invalid image {"outerImage": {"message": "bad"}}')
        self.assertEqual(provider_error_message(http_error(b"error code: 1010\n")), "error code: 1010")
        self.assertEqual(len(provider_error_message(http_error(b"x" * 5000))), 200)
        self.assertIsNone(provider_error_message(http_error(b"")))
        with patch("urllib.request.urlopen", side_effect=http_error(detail)), self.assertRaises(CaptchaSolverError) as raised:
            urllib_transport(MagicMock(), 5)
        self.assertEqual((raised.exception.code, raised.exception.provider_message),
                         ("CAPTCHA_API_HTTP_400", 'Invalid image {"outerImage": {"message": "bad"}}'))

    def test_settings_build_the_client_only_when_enabled(self) -> None:
        """Keep the solver off by default and hide the key from the settings repr."""

        page = MagicMock()
        self.assertIsNone(api_from_settings(ScraperSettings(captcha_solver="none"), page))
        self.assertIsInstance(api_from_settings(ScraperSettings(), page), InPageSolver)
        settings = ScraperSettings(captcha_solver="sadcaptcha", captcha_api_key="secret-key")
        self.assertIsInstance(api_from_settings(settings, page), SadCaptchaClient)
        self.assertNotIn("secret-key", repr(settings))
        self.assertIsInstance(api_from_settings(ScraperSettings(captcha_solver="eulerstream", captcha_api_key="k"), page),
                              EulerStreamClient)


def multipart_fields(request: Any) -> dict[str, bytes]:
    """Split a recorded multipart body into field name to file bytes."""

    boundary = request.get_header("Content-type").split("boundary=", 1)[1].encode()
    fields: dict[str, bytes] = {}
    for part in request.data.split(b"--" + boundary)[1:-1]:
        head, _, content = part.strip(b"\r\n").partition(b"\r\n\r\n")
        name = head.split(b'name="', 1)[1].split(b'"', 1)[0].decode()
        content_type = head.split(b"Content-Type: ", 1)[1].decode()
        filename = head.split(b'filename="', 1)[1].split(b'"', 1)[0].decode()
        assert (content_type, filename) == ("image/png", f"{name}.png"), (content_type, filename)
        fields[name] = content
    return fields


class EulerStreamClientTests(unittest.TestCase):
    """Check Euler Stream's multipart protocol, header auth and wrapped answers."""

    def client(self, body: Any, captured: list[Any] | None = None) -> EulerStreamClient:
        """Build a client whose transport records the request and returns ``body``."""

        def transport(request, timeout):
            """Record the outgoing request and reply with the fixed body."""

            if captured is not None:
                captured.append((request, timeout))
            return body if isinstance(body, bytes) else json.dumps(body).encode()

        return EulerStreamClient("https://tiktok.eulerstream.com/", "secret-key", 7, transport)

    def test_each_route_uploads_images_and_parses_answers(self) -> None:
        """Upload decoded images to /tiktok/captchas/* with x-api-key and read the response member."""

        captured: list[Any] = []
        image = base64.b64decode(PIXEL)
        self.assertEqual(self.client({"code": 200, "response": {"angle": 123, "time_ms": 9}}, captured).rotate(PIXEL, PIXEL), 123)
        self.assertEqual(self.client({"code": 200, "response": {"x": 0.42}}, captured).puzzle(PIXEL, PIXEL), 0.42)
        points = {"code": 200, "response": {"point_1": {"x": 0.1, "y": 0.2}, "point_2": {"x": 0.3, "y": 0.4}}}
        self.assertEqual(self.client(points, captured).shapes(PIXEL), ((0.1, 0.2), (0.3, 0.4)))
        self.assertEqual([request.full_url for request, _ in captured],
                         [f"https://tiktok.eulerstream.com/tiktok/captchas/{name}" for name in ("whirl", "puzzle", "shapes")])
        self.assertEqual([multipart_fields(request) for request, _ in captured],
                         [{"outerImage": image, "innerImage": image}, {"backgroundImage": image, "pieceImage": image},
                          {"shapesCaptchaImage": image}])
        for request, timeout in captured:
            self.assertEqual((request.get_method(), request.get_header("X-api-key"), timeout), ("POST", "secret-key", 7))
            self.assertEqual(request.get_header("User-agent"), "tiktok-scraper/1.0")
            self.assertNotIn("secret-key", request.full_url)

    def test_missing_or_invalid_answers_are_rejected(self) -> None:
        """Map a null response to NO_ANSWER and malformed or out-of-range values to INVALID_RESPONSE."""

        cases = (({"code": 500, "response": None, "message": "x"}, "CAPTCHA_API_NO_ANSWER"),
                 ({"code": 200}, "CAPTCHA_API_NO_ANSWER"), ({"code": 200, "response": {"angle": 361}}, "CAPTCHA_API_INVALID_RESPONSE"),
                 ({"code": 200, "response": [1]}, "CAPTCHA_API_INVALID_RESPONSE"), (b"<html>", "CAPTCHA_API_INVALID_RESPONSE"))
        for body, code in cases:
            with self.subTest(body=body), self.assertRaises(CaptchaSolverError) as raised:
                self.client(body).rotate(PIXEL, PIXEL)
            self.assertEqual(raised.exception.code, code)
        with self.assertRaises(CaptchaSolverError) as raised:
            self.client({"code": 200, "response": {"point_1": {"x": 0.1, "y": 0.2}}}).shapes(PIXEL)
        self.assertEqual(raised.exception.code, "CAPTCHA_API_INVALID_RESPONSE")

    def test_undecodable_image_and_plain_http_are_refused(self) -> None:
        """Fail before sending on non-base64 or non-image bytes, and never send the key over http."""

        for image in ("not base64!", base64.b64encode(b"plain text, not an image").decode()):
            with self.subTest(image=image), self.assertRaises(CaptchaSolverError) as raised:
                self.client({"code": 200, "response": {"angle": 1}}).rotate(image, PIXEL)
            self.assertEqual(raised.exception.code, "CAPTCHA_IMAGE_UNREADABLE")
        with self.assertRaises(ValueError):
            EulerStreamClient("http://tiktok.eulerstream.com", "k", 5)


class SolverConfigTests(unittest.TestCase):
    """Validate solver environment variables before any browser launch."""

    def test_solver_requires_key_and_https_url(self) -> None:
        """Accept an Euler Stream URL with a key; reject a missing key, http or a query string."""

        with patch.dict(os.environ, {"TIKTOK_CAPTCHA_SOLVER": "sadcaptcha", "TIKTOK_CAPTCHA_API_KEY": "k",
                                     "TIKTOK_CAPTCHA_API_URL": "https://tiktok.eulerstream.com/api/v1"}, clear=True):
            settings = load_settings()
        self.assertEqual((settings.captcha_solver, settings.captcha_api_url, settings.captcha_max_attempts),
                         ("sadcaptcha", "https://tiktok.eulerstream.com/api/v1", 3))
        for solver, url in (("sadcaptcha", "https://www.sadcaptcha.com/api/v1"), ("eulerstream", "https://tiktok.eulerstream.com")):
            with self.subTest(solver=solver), patch.dict(os.environ, {"TIKTOK_CAPTCHA_SOLVER": solver, "TIKTOK_CAPTCHA_API_KEY": "k",
                                                                      "TIKTOK_CAPTCHA_API_URL": ""}, clear=True):
                self.assertEqual(load_settings().captcha_api_url, url)
        for overrides in ({"TIKTOK_CAPTCHA_SOLVER": "sadcaptcha"},
                          {"TIKTOK_CAPTCHA_SOLVER": "sadcaptcha", "TIKTOK_CAPTCHA_API_KEY": "k", "TIKTOK_CAPTCHA_API_URL": "http://x/api"},
                          {"TIKTOK_CAPTCHA_SOLVER": "sadcaptcha", "TIKTOK_CAPTCHA_API_KEY": "k", "TIKTOK_CAPTCHA_API_URL": "https://x/api?licenseKey=a"},
                          {"TIKTOK_CAPTCHA_SOLVER": "2captcha"}, {"TIKTOK_CAPTCHA_MAX_ATTEMPTS": "0"}):
            with self.subTest(overrides=overrides), patch.dict(os.environ, overrides, clear=True), self.assertRaises(ValueError):
                load_settings()


class DragPathTests(unittest.TestCase):
    """Plan pointer paths that end exactly on target but are not straight constant-speed lines."""

    def test_path_decelerates_overshoots_and_settles_on_target(self) -> None:
        """Finish at the requested offset after passing it slightly."""

        path = drag_path(150, lambda low_value, high_value: (low_value + high_value) / 2)
        offsets = [dx for dx, _, _ in path]
        self.assertEqual(offsets[-1], 150)
        self.assertGreater(max(offsets), 150)
        first_steps = offsets[1] - offsets[0]
        late_steps = offsets[-5] - offsets[-6]
        self.assertGreater(first_steps, late_steps)
        self.assertTrue(all(pause > 0 for _, _, pause in path))

    def test_short_drag_has_no_overshoot(self) -> None:
        """Never move past a target too close to the start to carry one."""

        self.assertLessEqual(max(dx for dx, _, _ in drag_path(5, low)), 5)


ROTATE_V2 = """
<div class="captcha-verify-container"><div><div>
  <div style="position:relative;width:200px;height:200px"><img id="outer" src="__IMAGE__" width="200" height="200">
    <img id="inner" class="cap-absolute" src="__IMAGE__" width="120" height="120" style="position:absolute;left:40px;top:40px"></div>
  <div class="cap-w-full"><div class="cap-rounded-full" style="position:relative;width:340px;height:40px;background:#ddd">
    <div draggable="true" id="handle" style="position:absolute;left:0;top:0;width:40px;height:40px;background:#333"></div>
  </div></div>
  <button id="captcha_refresh_button" onclick="this.dataset.count=(+this.dataset.count||0)+1">refresh</button>
</div></div></div>
<script>
  const handle = document.getElementById('handle'); let start = null; window.releases = [];
  const turn = angle => {
    document.getElementById('inner').style.transform = `rotate(${angle / 2}deg)`;
    document.getElementById('outer').style.transform = `rotate(${-angle / 2}deg)`;
  };
  handle.addEventListener('dragstart', event => event.preventDefault());
  handle.addEventListener('mousedown', event => { start = event.clientX; });
  document.addEventListener('mousemove', event => {
    if (start === null) return;
    const left = Math.max(0, Math.min(300, event.clientX - start));
    handle.style.left = left + 'px'; turn(left / 300 * 360);
  });
  document.addEventListener('mouseup', () => {
    if (start === null) return; start = null;
    const angle = parseFloat(handle.style.left) / 300 * 360; window.releases.push(angle); document.body.dataset.release = angle;
    if (Math.abs(angle - window.expected) < 10) document.querySelector('.captcha-verify-container').remove();
    else { handle.style.left = '0px'; turn(0); }
  });
</script>""".replace("__IMAGE__", IMAGE)

PUZZLE_V1 = """
<div class="captcha-disable-scroll">
  <img id="captcha-verify-image" src="__IMAGE__" width="340" height="212">
  <img class="captcha_verify_img_slide" src="__IMAGE__" width="68" height="68">
  <div style="position:relative;width:340px;height:40px"><div class="secsdk-captcha-drag-icon" id="handle"
    style="position:absolute;left:0;top:0;width:40px;height:40px;background:#333"></div></div>
</div>
<script>
  const handle = document.getElementById('handle'); let start = null; window.releases = [];
  handle.addEventListener('mousedown', event => { start = event.clientX; });
  document.addEventListener('mouseup', event => {
    if (start === null) return; const moved = event.clientX - start; start = null; window.releases.push(moved);
    if (Math.abs(moved - window.expected) < 4) document.querySelector('.captcha-disable-scroll').remove();
  });
</script>""".replace("__IMAGE__", IMAGE)

SHAPES_V2 = """
<div class="captcha-verify-container"><div class="cap-relative">
  <img src="__IMAGE__" width="400" height="200" id="image">
  <button class="cap-w-full" id="submit">Confirm</button>
</div></div>
<script>
  window.clicks = [];
  document.getElementById('image').addEventListener('click', event => {
    const box = event.target.getBoundingClientRect();
    window.clicks.push([(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height]);
  });
  document.getElementById('submit').addEventListener('click', () => {
    const ok = window.clicks.length === 2 && Math.abs(window.clicks[0][0] - 0.25) < 0.02 && Math.abs(window.clicks[1][1] - 0.75) < 0.02;
    if (ok) document.querySelector('.captcha-verify-container').remove();
  });
</script>""".replace("__IMAGE__", IMAGE)


# The panel seen in production on 27/12/2026: no picture, a message and the two buttons. `__ACTION__` is what
# its refresh button does.
EXPIRED_PANEL = """
<div class="captcha-verify-container" id="captcha-verify-container-main-page"><p>__TEXT__</p>
  <button id="captcha_refresh_button" onclick="__ACTION__">refresh</button>
  <button id="captcha_close_button" onclick="this.closest('.captcha-verify-container').remove(); localStorage.closed = 1">close</button>
</div>"""
TIMED_OUT = "Verification timed out. Please close this window."


# Build a ring and a disc cut from one picture, the disc turned back by `angle` degrees, as PNG base64.
# A negative angle returns a featureless (uniform grey) pair.
SYNTHETIC_WHIRL_JS = """angle => {
  const size = 210, disc = 128, hole = disc / 2;
  const picture = document.createElement('canvas'); picture.width = picture.height = size;
  const draw = picture.getContext('2d');
  if (angle < 0) { draw.fillStyle = '#888'; draw.fillRect(0, 0, size, size); }
  else {
    const gradient = draw.createConicGradient(0.7, size / 2, size / 2);
    ['#d33', '#3a3', '#33d', '#dd3', '#3dd', '#d3d', '#d33'].forEach((color, index) => gradient.addColorStop(index / 6, color));
    draw.fillStyle = gradient; draw.fillRect(0, 0, size, size);
    let seed = 7; const random = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let index = 0; index < 40; index++) {
      draw.fillStyle = `rgb(${255 * random()},${255 * random()},${255 * random()})`;
      draw.fillRect(size * random(), size * random(), 6 + 30 * random(), 6 + 30 * random());
    }
  }
  const outer = document.createElement('canvas'); outer.width = outer.height = size;
  const ring = outer.getContext('2d'); ring.drawImage(picture, 0, 0);
  ring.fillStyle = '#fff'; ring.beginPath(); ring.arc(size / 2, size / 2, hole, 0, 2 * Math.PI); ring.fill();
  const inner = document.createElement('canvas'); inner.width = inner.height = disc;
  const centre = inner.getContext('2d');
  centre.beginPath(); centre.arc(hole, hole, hole, 0, 2 * Math.PI); centre.clip();
  centre.translate(hole, hole); centre.rotate(-Math.max(angle, 0) * Math.PI / 180);
  centre.drawImage(picture, -size / 2, -size / 2);
  const body = canvas => canvas.toDataURL('image/png').split(',')[1];
  return {outer: body(outer), inner: body(inner)};
}"""


class SolverBrowserTests(unittest.TestCase):
    """Drive real Chromium against controlled challenge fixtures modelled on TikTok's selectors."""

    @classmethod
    def setUpClass(cls) -> None:
        """Launch one headless Chromium for every fixture, through the driver the env selects."""

        if os.environ.get("TIKTOK_TEST_DRIVER") == "patchright":
            cls.playwright = patchright_sync_playwright().start()
            cls.browser = cls.playwright.chromium.launch(headless=True, channel="chrome")
        else:
            cls.playwright = sync_playwright().start()
            cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls) -> None:
        """Close the fixture browser and its driver."""

        cls.browser.close()
        cls.playwright.stop()

    def load(self, document: str, expected: float) -> Any:
        """Serve ``document`` as a TikTok page and set the answer the fixture accepts."""

        context = self.browser.new_context(viewport={"width": 1000, "height": 800})
        self.addCleanup(context.close)
        page = context.new_page()
        # The answer lives in the document: Patchright evaluates in an isolated world the page cannot see.
        body = f"<html><body><script>window.expected = {expected};</script>{document}</body></html>"
        page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=body))
        page.goto("https://www.tiktok.com/@fixture")
        return page

    def load_pages(self, documents: list[str], expected: float = 90) -> tuple[Any, list[str]]:
        """Serve one document per page load, repeating the last, and return the page with its request log."""

        page = self.load(documents[0], expected)
        requests: list[str] = []

        def answer(route: Any) -> None:
            """Serve the document of this load."""

            requests.append(route.request.url)
            document = documents[min(len(requests), len(documents) - 1)]
            route.fulfill(status=200, content_type="text/html",
                          body=f"<html><body><script>window.expected = {expected};</script>{document}</body></html>")

        page.unroute("**/*")
        page.route("**/*", answer)
        return page, requests

    def solve(self, page: Any, api: FakeApi, attempts: int = 2, settle: float = 10, reload: Any = None,
              reload_rounds: int = 0, missed_probes: tuple[int, ...] = ()) -> bool:
        """Run the solver with a short budget and a container-visibility challenge probe (page or frames).

        ``missed_probes`` numbers the probes, from 1, that wrongly report no challenge.
        """

        probes = 0

        def present() -> bool:
            """Report a challenge container in the page or any of its frames, except on a missed probe."""

            nonlocal probes
            probes += 1
            if probes in missed_probes:
                return False
            return any(visible(frame, ".captcha-verify-container, .captcha-disable-scroll", 0.1) for frame in page.frames)

        return solve_challenge(page, api, Deadline.after(60), attempts, present, low, settle, reload,
                               reload_rounds)

    def test_expired_panel_is_refreshed_then_solved(self) -> None:
        """Press the panel's own refresh button first and answer the challenge it brings."""

        # The rotate fixture's script cannot run from innerHTML, so the refresh button swaps two rendered panels.
        document = (EXPIRED_PANEL.replace("__TEXT__", TIMED_OUT).replace(
            "__ACTION__", "document.getElementById('hide').remove(); this.closest('.captcha-verify-container').remove()")
            + f'<style id="hide">#fresh{{display:none}}</style><div id="fresh">{ROTATE_V2}</div>')
        page, requests = self.load_pages([document])
        api, reload = FakeApi(angle=90), MagicMock()
        with self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertTrue(self.solve(page, api, attempts=1, reload=reload))
        reload.assert_not_called()
        self.assertEqual((len(api.calls), requests), (1, []))
        events = [record.getMessage() for record in logs.records]
        self.assertIn("captcha_reopened", events)
        self.assertNotIn("captcha_layout_unknown", events)
        self.assertEqual(next(record for record in logs.records if record.getMessage() == "captcha_expired").error_code, "CAPTCHA_EXPIRED")

    def test_panel_that_stays_expired_is_closed_and_reloaded(self) -> None:
        """Close the panel, load the page again and answer the challenge shown there."""

        page, requests = self.load_pages([EXPIRED_PANEL.replace("__TEXT__", TIMED_OUT).replace("__ACTION__", ""), ROTATE_V2])
        api = FakeApi(angle=90)
        self.assertTrue(self.solve(page, api, attempts=1, reload=lambda: page.goto(page.url)))
        self.assertEqual((len(api.calls), len(requests)), (1, 1))
        self.assertEqual(page.evaluate("localStorage.closed"), "1")

    def test_closing_the_panel_alone_is_not_success(self) -> None:
        """Give up after two rounds when every reload brings the expired panel back."""

        page, requests = self.load_pages([EXPIRED_PANEL.replace("__TEXT__", TIMED_OUT).replace("__ACTION__", "")])
        api = FakeApi(angle=90)
        with patch("tiktok_scraper.captcha.REOPEN_SETTLE_SECONDS", 1), self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertFalse(self.solve(page, api, attempts=3, reload=lambda: page.goto(page.url)))
        self.assertEqual((api.calls, len(requests)), ([], 2))
        self.assertNotIn("captcha_reopened", [record.getMessage() for record in logs.records])

    def test_reload_without_a_challenge_continues(self) -> None:
        """Go on when the reloaded page asks for no verification."""

        page, requests = self.load_pages([EXPIRED_PANEL.replace("__TEXT__", TIMED_OUT).replace("__ACTION__", ""), "<p>videos</p>"])
        self.assertTrue(self.solve(page, FakeApi(), reload=lambda: page.goto(page.url)))
        self.assertEqual(len(requests), 1)

    def test_empty_panel_with_unknown_wording_counts_as_expired(self) -> None:
        """Recognise the panel by its missing picture, only after the time a challenge may take to load."""

        page, requests = self.load_pages([EXPIRED_PANEL.replace("__TEXT__", "Another wording").replace("__ACTION__", ""), ROTATE_V2])
        api = FakeApi(angle=90)
        with patch("tiktok_scraper.captcha.REOPEN_SETTLE_SECONDS", 1), self.assertLogs("scraper.tiktok", logging.WARNING) as logs:
            self.assertTrue(self.solve(page, api, attempts=1, settle=1, reload=lambda: page.goto(page.url)))
        expired = next(record for record in logs.records if record.getMessage() == "captcha_expired")
        self.assertFalse(expired.browser_diagnostic["text_matched"])
        self.assertNotIn("Another wording", json.dumps(expired.browser_diagnostic))
        self.assertEqual(len(requests), 1)

    def test_expired_panel_without_reload_is_left_alone(self) -> None:
        """Report the expired panel without touching it when the caller cannot reload the page."""

        page, _ = self.load_pages([EXPIRED_PANEL.replace("__TEXT__", TIMED_OUT).replace("__ACTION__", "localStorage.refreshed = 1")])
        with self.assertLogs("scraper.tiktok", logging.WARNING):
            self.assertFalse(self.solve(page, FakeApi()))
        self.assertEqual(page.evaluate("[localStorage.refreshed ?? null, localStorage.closed ?? null]"), [None, None])

    def test_rotate_challenge_is_dragged_to_the_answered_angle(self) -> None:
        """Convert 90 degrees into a slider offset over the bar's free travel and clear the challenge."""

        page = self.load(ROTATE_V2, 90)
        self.assertEqual(identify_captcha(page), CaptchaKind.ROTATE_V2)
        api = FakeApi(angle=90)
        self.assertTrue(self.solve(page, api))
        self.assertEqual(api.calls, [("rotate", (PIXEL, PIXEL))])

    def test_rotate_drag_stops_on_the_rendered_relative_rotation(self) -> None:
        """Stop the drag once inner minus outer rotation reaches the answer, for angles past 180 too."""

        for angle in (40, 250):
            with self.subTest(angle=angle):
                page = self.load(ROTATE_V2, angle)
                self.assertTrue(self.solve(page, FakeApi(angle=angle), attempts=1))
                release = float(page.locator("body").get_attribute("data-release"))
                self.assertGreaterEqual(release, angle)
                self.assertLess(release, angle + 10)

    def test_in_page_solver_finds_a_known_rotation(self) -> None:
        """Estimate the turn that realigns a synthetic disc with its ring, and refuse a featureless pair."""

        page = self.load("<p>blank</p>", 0)
        for expected in (37, 191, 318):
            images = page.evaluate(SYNTHETIC_WHIRL_JS, expected)
            solver = InPageSolver(page, lambda: (210, 128))
            with self.subTest(expected=expected):
                found = solver.rotate(images["outer"], images["inner"])
                self.assertLessEqual(min(abs(found - expected), 360 - abs(found - expected)), 3)
        blank = page.evaluate(SYNTHETIC_WHIRL_JS, -1)
        with self.assertRaises(CaptchaSolverError) as raised:
            InPageSolver(page, lambda: (210, 128)).rotate(blank["outer"], blank["inner"])
        self.assertEqual(raised.exception.code, "CAPTCHA_LOCAL_LOW_CONFIDENCE")
        with self.assertRaises(CaptchaSolverError) as raised:
            InPageSolver(page, lambda: (210, 128)).puzzle(PIXEL, PIXEL)
        self.assertEqual(raised.exception.code, "CAPTCHA_KIND_UNSUPPORTED")

    def test_rejected_rotate_answer_refreshes_and_reports_failure(self) -> None:
        """Retry after a wrong answer, click refresh, and return False when attempts run out."""

        page = self.load(ROTATE_V2, 270)
        api = FakeApi(angle=90)
        self.assertFalse(self.solve(page, api, attempts=2))
        self.assertEqual(len(api.calls), 2)
        self.assertEqual(page.locator("#captcha_refresh_button").get_attribute("data-count"), "2")

    def test_puzzle_challenge_slides_to_the_answered_proportion(self) -> None:
        """Move the handle by proportion times the puzzle width (0.5 x 340 = 170 px)."""

        page = self.load(PUZZLE_V1, 170)
        self.assertEqual(identify_captcha(page), CaptchaKind.PUZZLE_V1)
        self.assertTrue(self.solve(page, FakeApi(proportion=0.5)))

    def test_shapes_challenge_clicks_both_points_and_submits(self) -> None:
        """Click the two answered points relative to the image box, then confirm."""

        page = self.load(SHAPES_V2, 0)
        self.assertEqual(identify_captcha(page), CaptchaKind.SHAPES_V2)
        self.assertTrue(self.solve(page, FakeApi()))

    def test_rejected_key_stops_without_retrying(self) -> None:
        """A 4xx from the provider (bad key, no quota) ends solving after one call."""

        page = self.load(ROTATE_V2, 90)
        api = FakeApi(error=CaptchaSolverError("rejected", code="CAPTCHA_API_HTTP_402"))
        with self.assertLogs("scraper.tiktok", logging.WARNING):
            self.assertFalse(self.solve(page, api, attempts=3))
        self.assertEqual(len(api.calls), 1)

    def test_unknown_layout_is_reported_not_guessed(self) -> None:
        """Leave an unrecognised challenge to the human fallback, logging a payload-free DOM skeleton."""

        page = self.load('<div class="captcha-verify-container"><p>secret-text</p><img class="cap-new" '
                         f'src="{IMAGE}" width="50" height="50"></div>', 0)
        api = FakeApi()
        with self.assertLogs("scraper.tiktok", logging.WARNING) as logs:
            self.assertFalse(self.solve(page, api, settle=1))
        self.assertEqual(api.calls, [])
        record = next(record for record in logs.records if record.getMessage() == "captcha_layout_unknown")
        skeleton = record.browser_diagnostic["page_skeleton"]
        self.assertEqual(skeleton[0]["classes"], ["captcha-verify-container"])
        self.assertEqual([child["tag"] for child in skeleton[0]["children"]], ["p", "img"])
        self.assertEqual(skeleton[0]["children"][1]["natural"], [1, 1])
        self.assertNotIn("secret-text", json.dumps(record.browser_diagnostic))
        self.assertNotIn("base64", json.dumps(record.browser_diagnostic))
        self.assertEqual(record.browser_diagnostic["frame_count"], 0)

    def test_rotate_images_rendering_late_are_waited_for(self) -> None:
        """Keep looking while the container is shown but the disc image is not rendered yet."""

        delayed = ('<style id="delay">#inner{display:none}</style>' + ROTATE_V2 +
                   "<script>setTimeout(() => document.getElementById('delay').remove(), 1500);</script>")
        page = self.load(delayed, 90)
        self.assertIsNone(identify_captcha(page))
        api = FakeApi(angle=90)
        with self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertTrue(self.solve(page, api, attempts=1))
        self.assertEqual(len(api.calls), 1)
        settled = next(record for record in logs.records if record.getMessage() == "captcha_layout_settled")
        self.assertGreaterEqual(settled.settle_seconds, 0.5)
        stdout = json.loads(JsonFormatter().format(settled))
        self.assertEqual((stdout["captcha_kind"], stdout["in_frame"]), ("rotate_v2", False))
        self.assertGreaterEqual(stdout["settle_seconds"], 0.5)

    def test_challenge_missed_by_one_probe_while_rendering_is_still_solved(self) -> None:
        """Look again when one probe misses a rendering challenge (production, 29/12/2026) instead of giving up."""

        delayed = ('<style id="delay">#inner{display:none}</style>' + ROTATE_V2 +
                   "<script>setTimeout(() => document.getElementById('delay').remove(), 2500);</script>")
        page = self.load(delayed, 90)
        api = FakeApi(angle=90)
        with self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertTrue(self.solve(page, api, attempts=1, missed_probes=(1,)))
        self.assertEqual(len(api.calls), 1)
        ended = next(record for record in logs.records if record.getMessage() == "captcha_settle_ended")
        self.assertEqual(json.loads(JsonFormatter().format(ended))["error_code"], "CAPTCHA_NOT_VISIBLE")

    def test_failed_attempts_reload_the_page_for_a_new_challenge(self) -> None:
        """Answer the challenge of a reloaded page after every attempt on the first one was rejected."""

        page, requests = self.load_pages([ROTATE_V2, ROTATE_V2.replace("window.expected", "180")])
        api = FakeApi(angle=180)
        with self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertTrue(self.solve(page, api, reload=lambda: page.goto(page.url), reload_rounds=1))
        self.assertEqual((len(api.calls), len(requests)), (3, 1))
        self.assertIn("captcha_page_reloaded", [record.getMessage() for record in logs.records])

    def test_reloads_are_bounded(self) -> None:
        """Give up after the allowed reloads; without a round the page is never reloaded."""

        for rounds, calls in ((0, 1), (1, 2)):
            with self.subTest(rounds=rounds):
                page, requests = self.load_pages([ROTATE_V2])
                api = FakeApi(angle=180)
                self.assertFalse(self.solve(page, api, attempts=1, reload=lambda page=page: page.goto(page.url),
                                            reload_rounds=rounds))
                self.assertEqual((len(api.calls), len(requests)), (calls, rounds))

    def test_in_page_solver_measures_the_located_challenge(self) -> None:
        """Measure the layout already located instead of re-locating it, which can miss on a slow page."""

        page = self.load(ROTATE_V2, 90)
        measured: list[tuple[float, float]] = []

        def fake_rotate(solver: InPageSolver, outer_b64: str, inner_b64: str) -> float:
            """Record the sizes the solver would use and answer the fixture's angle."""

            measured.append(solver._layout_sizes())
            return 90.0

        def relocate() -> tuple[float, float]:
            """Stand for a re-location that misses the challenge."""

            raise CaptchaSolverError("No rotate challenge is visible", code="CAPTCHA_KIND_UNSUPPORTED")

        with patch.object(InPageSolver, "rotate", fake_rotate):
            self.assertTrue(self.solve(page, InPageSolver(page, relocate), attempts=1))
        self.assertEqual(measured, [(200, 120)])

    def test_rotate_challenge_inside_a_frame_is_solved(self) -> None:
        """Locate, read and drag a rotate challenge rendered in a child frame."""

        inner = f"<html><body style='margin:0'><script>window.expected = 90;</script>{ROTATE_V2}</body></html>"
        frame = (f'<iframe srcdoc="{html.escape(inner, quote=True)}" '
                 'style="position:absolute;left:0;top:0;width:900px;height:700px;border:0"></iframe>')
        page = self.load(frame, 0)
        page.wait_for_function("() => document.querySelector('iframe').contentDocument?.querySelector('#handle')")
        self.assertEqual(identify_captcha(page), CaptchaKind.ROTATE_V2)
        api = FakeApi(angle=90)
        with self.assertLogs("scraper.tiktok", logging.INFO) as logs:
            self.assertTrue(self.solve(page, api, attempts=2))
        self.assertEqual(api.calls[0], ("rotate", (PIXEL, PIXEL)))
        solved = next(record for record in logs.records if record.getMessage() == "captcha_solved")
        self.assertTrue(solved.in_frame)


class PatchrightSolverBrowserTests(unittest.TestCase):
    """Repeat the fixtures under Patchright, the production engine, whose evaluate runs isolated.

    Two sync drivers in one process leave a running event loop behind for later asyncio tests, so
    the Patchright run happens in its own interpreter.
    """

    @unittest.skipUnless(Path(GOOGLE_CHROME).exists(), "Google Chrome is installed only in the scraper image")
    def test_fixtures_pass_under_patchright(self) -> None:
        """Run SolverBrowserTests in a child process with Patchright and Google Chrome."""

        result = subprocess.run(  # noqa: S603 - fixed interpreter and module arguments
            [sys.executable, "-m", "unittest", "test_captcha.SolverBrowserTests"],
            cwd=Path(__file__).parent, env={**os.environ, "TIKTOK_TEST_DRIVER": "patchright"},
            capture_output=True, text=True, timeout=300, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])


class CheckPageAccessSolverTests(unittest.TestCase):
    """Route a detected challenge to the solver before the manual wait."""

    def page(self) -> MagicMock:
        """Return a trusted page mock without a login form."""

        page = MagicMock()
        page.url = "https://www.tiktok.com/@fixture"
        return page

    def test_solved_challenge_continues_even_headless(self) -> None:
        """A headless poll proceeds once the solver clears the challenge."""

        settings = ScraperSettings(captcha_solver="sadcaptcha", captcha_api_key="k", challenge_pause_min_seconds=0,
                                   challenge_pause_max_seconds=0)
        with patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                patch("tiktok_scraper.browser.solve_challenge", return_value=True) as solver, \
                patch("tiktok_scraper.browser.visible_element", return_value=False):
            check_page_access(self.page(), settings, Deadline.after(30))
        solver.assert_called_once()

    def test_failed_solver_without_human_wait_raises(self) -> None:
        """Without a visible session to fall back on, an unsolved challenge fails the target."""

        settings = ScraperSettings(captcha_solver="sadcaptcha", captcha_api_key="k", pacing_enabled=False)
        with patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                patch("tiktok_scraper.browser.solve_challenge", return_value=False), \
                self.assertRaises(ChallengeRequiredError):
            check_page_access(self.page(), settings, Deadline.after(30))

    def test_disabled_solver_keeps_the_manual_path(self) -> None:
        """With the solver off, behaviour stays the manual-only flow of ADR-0017."""

        with patch("tiktok_scraper.browser.page_has_challenge", return_value=True), \
                patch("tiktok_scraper.browser.solve_challenge") as solver, \
                self.assertRaises(ChallengeRequiredError):
            check_page_access(self.page(), ScraperSettings(captcha_solver="none", pacing_enabled=False), Deadline.after(30))
        solver.assert_not_called()


if __name__ == "__main__":
    unittest.main()
