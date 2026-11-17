"""Exercise the source-independent private API bound to real TikTok orchestration."""

import json
import logging
import os
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid7

from scraper_shared.api.routes import ApiRuntime
from test_parser_config import sample_item
from test_service import FakePublisher, fake_browser
from tiktok_scraper.api.app import _lifespan, app
from tiktok_scraper.api.worker import PollManager
from tiktok_scraper.config import ScraperSettings
from tiktok_scraper.errors import ChallengeRequiredError, TargetUnavailableError
from tiktok_scraper.parser import utc_now, video_event
from tiktok_scraper.service import TikTokScraperService
from trend_contracts import Source

# Polls write progress reports under report_root and the browser keeps a profile in session_dir;
# both default to image-only paths (/app/tmp, /app/session), so tests use a temporary directory.
_scratch = TemporaryDirectory(prefix="tiktok-test-")


def tearDownModule() -> None:
    """Remove the reports and browser profile written by this module's tests."""

    _scratch.cleanup()


def make_settings(**overrides: object) -> ScraperSettings:
    """Build settings whose reports and browser profile live in a temporary directory."""

    root = Path(_scratch.name)
    return ScraperSettings(report_root=root / "reports", session_dir=root / "session", **overrides)


def target(value: str) -> dict:
    """Build a complete backend command target for this source fixture."""

    if value.startswith("keyword:"):
        return {"kind": "KEYWORD", "query": value.removeprefix("keyword:")}
    return {"kind": "SEED", "target_key": value, "display_name": value, "channel_config": None}

async def request(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    """Send a JSON request through FastAPI in-process and return its HTTP response."""

    body = json.dumps(payload).encode() if payload is not None else b""
    messages = []

    async def receive() -> dict:
        """Provide the source-independent command body to the ASGI application."""

        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        """Capture the ASGI response for protocol assertions."""

        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "scheme": "http",
        "method": method, "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": [(b"content-type", b"application/json")], "client": ("127.0.0.1", 1234), "server": ("test", 8000),
    }
    await app(scope, receive, send)
    status = next(item["status"] for item in messages if item["type"] == "http.response.start")
    content = b"".join(item.get("body", b"") for item in messages if item["type"] == "http.response.body")
    return status, json.loads(content)

class ApiTests(unittest.IsolatedAsyncioTestCase):
    """Verify command receipt, source outcomes, idempotency, and minimal probes."""

    async def asyncSetUp(self) -> None:
        """Start one offline worker with both seed and keyword targets."""

        self.publisher = FakePublisher()
        settings = make_settings(pacing_enabled=False, target_delay_min_seconds=0, target_delay_max_seconds=0)
        self.service = TikTokScraperService(
            settings, {"vtv24news": "vtv24news"}, self.publisher,
            logging.getLogger("test.tiktok.api"), browser_factory=fake_browser,
            sampler=lambda minimum, maximum: minimum,
            keywords={"keyword:topic": "topic"},
        )
        self.manager = PollManager(self.service, logging.getLogger("test.tiktok.api"), source=Source.TIKTOK)
        await self.manager.start()
        app.state.runtime = ApiRuntime(self.manager, self.publisher, Source.TIKTOK)

    async def asyncTearDown(self) -> None:
        """Drain the queue and remove the test-only runtime."""

        await self.manager.stop()
        del app.state.runtime

    async def test_probes_do_not_open_a_browser(self) -> None:
        """Report process/broker readiness without claiming a live TikTok session."""

        with patch("tiktok_scraper.browser.sync_playwright") as browser:
            code, body = await request("GET", "/healthz")
            self.assertEqual((code, body["service"]), (200, "tiktok-scraper"))
            code, _body = await request("GET", "/readyz")
            self.assertEqual(code, 200)
            browser.assert_not_called()

    async def test_combined_command_returns_202_then_deduplicated_result(self) -> None:
        """Keep asynchronous command semantics and avoid duplicate execution on replay."""

        event = video_event(sample_item(), "vtv24news", 1, utc_now())
        command = {"command_id": str(uuid7()), "targets": [target("vtv24news"), target("keyword:topic")]}
        with patch("tiktok_scraper.service.collect_profile", return_value=[event]) as profile, patch("tiktok_scraper.service.collect_keyword", return_value=[event]):
            code, accepted = await request("POST", "/internal/polls", command)
            self.assertEqual(code, 202)
            await self.manager._queue.join()
            _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
            self.assertEqual(snapshot["state"], "COMPLETED")
            self.assertEqual(snapshot["result"]["items_published"], 1)
            code, replay = await request("POST", "/internal/polls", command)
            self.assertEqual((code, replay["poll_id"]), (200, accepted["poll_id"]))
            profile.assert_called_once()

    async def test_challenge_is_actionable_not_a_completed_empty_poll(self) -> None:
        """Expose CHALLENGE_REQUIRED so the backend can request human recovery."""

        with patch("tiktok_scraper.service.collect_profile", side_effect=ChallengeRequiredError("Manual verification required")):
            _code, accepted = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("vtv24news")]})
            await self.manager._queue.join()
        _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
        self.assertEqual((snapshot["state"], snapshot["error"]["code"]), ("FAILED", "CHALLENGE_REQUIRED"))
        self.assertEqual(self.publisher.health[-1]["status"], "DOWN")

    async def test_unverified_search_retains_partial_result_in_failed_snapshot(self) -> None:
        """Expose the new fatal code and acknowledged counts through the unchanged poll API."""

        self.service._settings = replace(self.service._settings, recovery_pause_min_seconds=0, recovery_pause_max_seconds=0)
        event = video_event(sample_item(), "vtv24news", 1, utc_now())
        failures = [TargetUnavailableError("Empty", code="EMPTY_RESULTS_OBSERVED") for _ in range(4)]
        with patch("tiktok_scraper.service.collect_keyword", side_effect=[[event], *failures]), \
             patch("tiktok_scraper.browsing.BrowsingController.fresh_page"):
            _code, accepted = await request("POST", "/internal/polls", {
                "command_id": str(uuid7()), "targets": [target(f"keyword:topic {index}") for index in range(5)]})
            await self.manager._queue.join()
        _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
        self.assertEqual((snapshot["state"], snapshot["error"]["code"]), ("FAILED", "SEARCH_RESULTS_UNVERIFIED"))
        self.assertEqual((snapshot["result"]["health_status"], snapshot["result"]["items_published"]), ("DEGRADED", 1))
        self.assertEqual(snapshot["result"]["targets_failed"], 4)

    async def test_invalid_and_conflicting_commands_keep_shared_error_codes(self) -> None:
        """Reject invalid targets, conflicting replays, and nonexistent poll IDs."""

        identity = str(uuid7())
        with patch("tiktok_scraper.service.collect_profile", return_value=[]):
            await request("POST", "/internal/polls", {"command_id": identity, "targets": [target("vtv24news")]})
            await self.manager._queue.join()
        code, body = await request("POST", "/internal/polls", {"command_id": identity, "targets": [target("keyword:topic")]})
        self.assertEqual((code, body["detail"]["code"]), (409, "COMMAND_ID_REUSED"))
        code, body = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("bad/handle")]})
        self.assertEqual((code, body["detail"]["code"]), (422, "INVALID_TARGET"))
        code, _body = await request("GET", "/internal/polls/missing")
        self.assertEqual(code, 404)


class LifespanTests(unittest.IsolatedAsyncioTestCase):
    """Verify the API owns one retained browser for its entire lifespan."""

    async def test_startup_and_shutdown_own_browser_and_kafka_lifecycles(self) -> None:
        """Launch Chromium without navigation and close it only during API shutdown."""

        # The app reads its settings from the environment; keep its profile and reports out of /app.
        scratch_env = {"TIKTOK_SESSION_DIR": f"{_scratch.name}/session", "TIKTOK_REPORT_ROOT": f"{_scratch.name}/reports"}
        with patch.dict(os.environ, scratch_env), patch("tiktok_scraper.api.app.KafkaPublisher") as publisher, \
                patch("tiktok_scraper.browser.sync_playwright") as browser:
            publisher.return_value.is_ready.return_value = True
            context = browser.return_value.start.return_value.chromium.launch_persistent_context.return_value
            context.pages[0].is_closed.return_value = False
            async with app.router.lifespan_context(app):
                code, _body = await request("GET", "/readyz")
                self.assertEqual(code, 200)
                browser.return_value.start.return_value.chromium.launch_persistent_context.assert_called_once()
                context.close.assert_not_called()
            context.close.assert_called_once()
            publisher.return_value.close.assert_called_once()
            del app.state.runtime


class BackendStartupTests(unittest.IsolatedAsyncioTestCase):
    """Verify API startup is independent of development target files."""

    async def test_startup_does_not_read_seed_or_keyword_files(self) -> None:
        """Start an empty-target worker with offline process dependencies."""

        with patch("tiktok_scraper.api.app.load_settings", return_value=make_settings(pacing_enabled=False, )), \
             patch("tiktok_scraper.api.app.KafkaPublisher"), \
             patch("pathlib.Path.read_text", side_effect=AssertionError("API must not read target files")), \
             patch("tiktok_scraper.service.PersistentBrowserRuntime"):
            async with _lifespan(app):
                self.assertTrue(app.state.runtime.manager.is_running)
                self.assertIsNone(app.state.runtime.setup_problem)
        del app.state.runtime
