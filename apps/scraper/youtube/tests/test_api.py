"""Exercise the real shared HTTP command contract bound to the YouTube service."""

import json
import logging
import unittest
from unittest.mock import MagicMock, patch
from uuid import uuid7

from scraper_shared.api.routes import ApiRuntime
from test_config_parser import CHANNEL, sample_video
from test_service import FakePublisher
from trend_contracts import Source
from youtube_scraper.api.app import _lifespan, app
from youtube_scraper.api.worker import PollManager
from youtube_scraper.config import ScraperSettings
from youtube_scraper.errors import YouTubeError
from youtube_scraper.parser import utc_now, video_event
from youtube_scraper.service import YouTubeScraperService


def target(value: str) -> dict:
    """Build a complete backend command target for this source fixture."""

    if value.startswith("keyword:"):
        return {"kind": "KEYWORD", "query": value.removeprefix("keyword:")}
    return {"kind": "SEED", "target_key": value, "display_name": value, "channel_config": None}


class ReadyPublisher(FakePublisher):
    """Expose broker metadata readiness without a real broker connection."""

    def is_ready(self, timeout=1) -> bool:
        """Return a healthy offline broker probe for command acceptance."""

        return True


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
    """Run source collection through the actual queue, HTTP routes, and poll snapshots."""

    async def asyncSetUp(self) -> None:
        """Start one source worker with offline API and publisher dependencies."""

        self.publisher = ReadyPublisher()
        self.client = MagicMock()
        self.client.with_timeout.return_value = self.client
        self.service = YouTubeScraperService(
            ScraperSettings(api_key="test", delay_seconds=0), {CHANNEL: {"channel_id": CHANNEL}},
            self.client, self.publisher, logging.getLogger("test.youtube.api"), keywords={"keyword:topic": "topic"},
        )
        self.manager = PollManager(self.service, logging.getLogger("test.youtube.api"), source=Source.YOUTUBE)
        await self.manager.start()
        app.state.runtime = ApiRuntime(self.manager, self.publisher, Source.YOUTUBE)

    async def asyncTearDown(self) -> None:
        """Drain source work and remove test-only HTTP runtime state."""

        await self.manager.stop()
        del app.state.runtime

    async def test_health_and_missing_key_readiness_do_not_consume_api_quota(self) -> None:
        """Expose process identity while blocking collection without configured credentials."""

        code, body = await request("GET", "/healthz")
        self.assertEqual((code, body["service"]), (200, "youtube-scraper"))
        app.state.runtime = ApiRuntime(self.manager, self.publisher, Source.YOUTUBE, "api_key_missing")
        code, body = await request("GET", "/readyz")
        self.assertEqual((code, body["reason"]), (503, "api_key_missing"))
        code, _body = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target(CHANNEL)]})
        self.assertEqual(code, 503)
        self.client.get.assert_not_called()

    async def test_combined_command_is_idempotent_and_returns_common_counters(self) -> None:
        """Deduplicate a video found by both configured paths within one accepted poll."""

        command = {"command_id": str(uuid7()), "targets": [target(CHANNEL), target("keyword:topic")]}
        with patch("youtube_scraper.service.collect_seed", return_value=[video_event(sample_video(), CHANNEL, utc_now())]) as seed:
            with patch("youtube_scraper.service.collect_keyword", return_value=[video_event(sample_video(), None, utc_now(), query="topic")]):
                code, accepted = await request("POST", "/internal/polls", command)
                self.assertEqual(code, 202)
                await self.manager._queue.join()
                _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
                self.assertEqual(snapshot["state"], "COMPLETED")
                self.assertEqual(snapshot["result"]["items_published"], 1)
                code, replay = await request("POST", "/internal/polls", command)
                self.assertEqual((code, replay["poll_id"]), (200, accepted["poll_id"]))
                seed.assert_called_once()

    async def test_invalid_target_conflicting_identity_and_unknown_poll(self) -> None:
        """Retain shared validation/error codes instead of implementing custom endpoints."""

        identity = str(uuid7())
        with patch("youtube_scraper.service.collect_seed", return_value=[]):
            await request("POST", "/internal/polls", {"command_id": identity, "targets": [target(CHANNEL)]})
            await self.manager._queue.join()
        code, body = await request("POST", "/internal/polls", {"command_id": identity, "targets": [target("keyword:topic")]})
        self.assertEqual((code, body["detail"]["code"]), (409, "COMMAND_ID_REUSED"))
        code, body = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("missing")]})
        self.assertEqual((code, body["detail"]["code"]), (422, "INVALID_TARGET"))
        code, body = await request("GET", "/internal/polls/missing")
        self.assertEqual((code, body["detail"]["code"]), (404, "POLL_NOT_FOUND"))

    async def test_quota_failure_is_actionable_in_http_status(self) -> None:
        """Mark a command FAILED when official quota is exhausted without retry loops."""

        with patch("youtube_scraper.service.collect_keyword", side_effect=YouTubeError("Quota exhausted", code="QUOTA_EXCEEDED")):
            _code, accepted = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("keyword:topic")]})
            await self.manager._queue.join()
        _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
        self.assertEqual(snapshot["state"], "FAILED")
        self.assertEqual(snapshot["error"]["code"], "QUOTA_EXCEEDED")


class LifespanTests(unittest.IsolatedAsyncioTestCase):
    """Check startup with no key without making an API validation request."""

    async def test_actual_lifespan_starts_and_closes_without_contacting_youtube(self) -> None:
        """Construct real service/worker dependencies and close the publisher on shutdown."""

        with patch("youtube_scraper.api.app.load_settings", return_value=ScraperSettings()):
            with patch("youtube_scraper.api.app.KafkaPublisher") as publisher:
                with patch("youtube_scraper.api.app.YouTubeApiClient") as client:
                    publisher.return_value.is_ready.return_value = True
                    async with app.router.lifespan_context(app):
                        code, body = await request("GET", "/readyz")
                        self.assertEqual((code, body["reason"]), (503, "api_key_missing"))
                    client.return_value.get.assert_not_called()
                    publisher.return_value.close.assert_called_once()
                    del app.state.runtime


class BackendStartupTests(unittest.IsolatedAsyncioTestCase):
    """Verify API startup is independent of development target files."""

    async def test_startup_does_not_read_seed_or_keyword_files(self) -> None:
        """Start an empty-target worker with offline process dependencies."""

        with patch("youtube_scraper.api.app.load_settings", return_value=ScraperSettings(api_key="test-key")), \
             patch("youtube_scraper.api.app.KafkaPublisher"), \
             patch("pathlib.Path.read_text", side_effect=AssertionError("API must not read target files")):
            async with _lifespan(app):
                self.assertTrue(app.state.runtime.manager.is_running)
                self.assertIsNone(app.state.runtime.setup_problem)
        del app.state.runtime
