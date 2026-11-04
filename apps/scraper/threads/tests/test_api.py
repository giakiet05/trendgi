"""Test actual ASGI routing and poll execution without starting a source browser."""

import asyncio
import json
import logging
import unittest
from unittest.mock import patch
from uuid import uuid7

from trend_contracts import HealthStatus, Source
from scraper_shared.api.commands import PollCommand, prepare_command, profile_targets
from threads_scraper.config import ScraperSettings

from scraper_shared.api.routes import ApiRuntime
from threads_scraper.api.app import app, _lifespan
from threads_scraper.api.worker import PollManager
from threads_scraper.errors import AuthRequiredError, CrawlTimeoutError
from threads_scraper.service import PollResult


def target(value: str) -> dict:
    """Build a complete backend command target for this source fixture."""

    if value.startswith("keyword:"):
        return {"kind": "KEYWORD", "query": value.removeprefix("keyword:")}
    return {"kind": "SEED", "target_key": value, "display_name": value, "channel_config": None}


class FakeService:
    """Return a source-specific result without network or browser access."""

    def __init__(self) -> None:
        """Initialize execution counters and an optional safe error."""

        self.calls = 0
        self.selected = None
        self.failure = None

    def prepare_command(self, command: PollCommand) -> PollCommand:
        """Resolve source defaults for the real queue without external I/O."""

        return prepare_command(command, Source.THREADS, ScraperSettings("", ""))

    def run_poll(self, selected_targets=None, output_root=None, *, poll_id=None, command=None, progress=None) -> PollResult:
        """Record one invocation and return the common command counters."""

        self.calls += 1
        seeds, keywords = profile_targets(command)
        self.selected = [*seeds, *keywords]
        if self.failure is not None:
            raise self.failure
        return PollResult(poll_id, HealthStatus.HEALTHY, 1, 0, 2, None)


class FakePublisher:
    """Expose a replaceable readiness result without contacting Kafka."""

    def is_ready(self, timeout=1) -> bool:
        """Return readiness for the offline API test."""

        return True


async def request(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    """Send an in-process ASGI HTTP request through the real FastAPI routes."""

    body = json.dumps(payload).encode() if payload is not None else b""
    messages = []

    async def receive() -> dict:
        """Supply the bounded JSON request body to the ASGI application."""

        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message: dict) -> None:
        """Capture response headers and body emitted by the ASGI application."""

        messages.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "scheme": "http", "method": method, "path": path, "raw_path": path.encode(),
        "query_string": b"", "root_path": "", "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1234), "server": ("test", 8000),
    }
    await app(scope, receive, send)
    response_status = next(message["status"] for message in messages if message["type"] == "http.response.start")
    response_body = b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")
    return response_status, json.loads(response_body)


class ApiTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the shared HTTP contract bound to the Threads source."""

    async def asyncSetUp(self) -> None:
        """Start an isolated command worker with offline dependencies."""

        self.service = FakeService()
        self.manager = PollManager(
            self.service, logging.getLogger("test.threads.api"), source=Source.THREADS,
        )
        await self.manager.start()
        app.state.runtime = ApiRuntime(self.manager, FakePublisher(), Source.THREADS)

    async def asyncTearDown(self) -> None:
        """Drain accepted commands and remove per-test application state."""

        await self.manager.stop()
        del app.state.runtime

    async def test_probes_report_threads_service(self) -> None:
        """Expose the correct source identity for liveness and readiness."""

        for path in ["/healthz", "/readyz"]:
            code, body = await request("GET", path)
            self.assertEqual(code, 200)
            self.assertEqual(body["service"], "threads-scraper")

    async def test_accepts_executes_and_replays_without_duplicate_work(self) -> None:
        """Verify the complete HTTP command lifecycle using the actual shared worker."""

        command = {"command_id": str(uuid7()), "targets": [target("example")]}
        code, accepted = await request("POST", "/internal/polls", command)
        self.assertEqual(code, 202)
        self.assertEqual(accepted["source"], "threads")
        for _attempt in range(100):
            code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
            if snapshot["state"] == "COMPLETED":
                break
            await asyncio.sleep(0.001)
        self.assertEqual(snapshot["state"], "COMPLETED")
        self.assertEqual(snapshot["result"]["items_published"], 2)
        code, replay = await request("POST", "/internal/polls", command)
        self.assertEqual(code, 200)
        self.assertEqual(replay["poll_id"], accepted["poll_id"])
        self.assertEqual(self.service.calls, 1)

    async def test_rejects_conflict_invalid_target_and_unknown_poll(self) -> None:
        """Return stable error codes for backend retry and validation decisions."""

        identity = str(uuid7())
        await request("POST", "/internal/polls", {"command_id": identity, "targets": [target("example")]})
        code, body = await request("POST", "/internal/polls", {"command_id": identity, "targets": [target("other")]})
        self.assertEqual((code, body["detail"]["code"]), (409, "COMMAND_ID_REUSED"))
        code, body = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("bad/handle")]})
        self.assertEqual((code, body["detail"]["code"]), (422, "INVALID_TARGET"))
        code, body = await request("GET", "/internal/polls/unknown")
        self.assertEqual((code, body["detail"]["code"]), (404, "POLL_NOT_FOUND"))

    async def test_blank_credentials_block_acceptance_without_opening_browser(self) -> None:
        """Expose configuration readiness before any command can touch Threads."""

        app.state.runtime = ApiRuntime(self.manager, FakePublisher(), Source.THREADS, "credentials_missing")
        code, body = await request("GET", "/readyz")
        self.assertEqual((code, body["reason"]), (503, "credentials_missing"))
        code, _body = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("example")]})
        self.assertEqual(code, 503)
        self.assertEqual(self.service.calls, 0)

    async def test_auth_failure_remains_actionable_in_status(self) -> None:
        """Expose AUTH_REQUIRED rather than flattening source login errors."""

        self.service.failure = AuthRequiredError("Owner login is required")
        _code, accepted = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("example")]})
        for _attempt in range(100):
            _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
            if snapshot["state"] == "FAILED":
                break
            await asyncio.sleep(0.001)
        self.assertEqual(snapshot["state"], "FAILED")
        self.assertEqual(snapshot["error"]["code"], "AUTH_REQUIRED")

    async def test_keyword_target_uses_existing_command_and_status_api(self) -> None:
        """Dispatch configured query IDs without adding endpoints or changing News commands."""

        await self.manager.stop()
        self.manager = PollManager(
            self.service, logging.getLogger("test.threads.api"), source=Source.THREADS,
        )
        await self.manager.start()
        app.state.runtime = ApiRuntime(self.manager, FakePublisher(), Source.THREADS)
        command = {"command_id": str(uuid7()), "targets": [target("example"), target("keyword:sample topic")]}
        code, accepted = await request("POST", "/internal/polls", command)
        self.assertEqual(code, 202)
        await self.manager._queue.join()
        code, result = await request("GET", "/internal/polls/" + accepted["poll_id"])
        self.assertEqual(result["state"], "COMPLETED")
        self.assertEqual(self.service.selected, ["example", "keyword:sample topic"])
        code, _replay = await request("POST", "/internal/polls", command)
        self.assertEqual(code, 200)
        self.assertEqual(self.service.calls, 1)

    async def test_poll_timeout_is_actionable_and_worker_can_take_next_command(self) -> None:
        """Expose POLL_TIMEOUT through HTTP and retain a usable command worker."""

        self.service.failure = CrawlTimeoutError("POLL_TIMEOUT")
        _code, accepted = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("example")]})
        await self.manager._queue.join()
        _code, snapshot = await request("GET", "/internal/polls/" + accepted["poll_id"])
        self.assertEqual(snapshot["state"], "FAILED")
        self.assertEqual(snapshot["error"]["code"], "POLL_TIMEOUT")
        self.service.failure = None
        _code, next_poll = await request("POST", "/internal/polls", {"command_id": str(uuid7()), "targets": [target("example")]})
        await self.manager._queue.join()
        _code, snapshot = await request("GET", "/internal/polls/" + next_poll["poll_id"])
        self.assertEqual(snapshot["state"], "COMPLETED")

    async def test_effective_options_participate_in_idempotency(self) -> None:
        """Treat omitted defaults as equivalent and reject changes to limits or targets."""

        command = {"command_id": str(uuid7()), "targets": [target("newcreator")]}
        code, accepted = await request("POST", "/internal/polls", command)
        self.assertEqual(code, 202)
        await self.manager._queue.join()
        code, replay = await request("POST", "/internal/polls", {**command, "options": {"seed_item_limit": 100}})
        self.assertEqual((code, replay["poll_id"]), (200, accepted["poll_id"]))
        for changed in (
            {**command, "options": {"seed_item_limit": 5}},
            {**command, "targets": [{**target("newcreator"), "display_name": "Changed"}]},
        ):
            code, body = await request("POST", "/internal/polls", changed)
            self.assertEqual((code, body["detail"]["code"]), (409, "COMMAND_ID_REUSED"))
        self.assertEqual(self.service.calls, 1)


class BackendStartupTests(unittest.IsolatedAsyncioTestCase):
    """Verify API startup is independent of development target files."""

    async def test_startup_does_not_read_seed_or_keyword_files(self) -> None:
        """Start an empty-target worker with offline process dependencies."""

        with patch("threads_scraper.api.app.load_settings", return_value=ScraperSettings("example", "test-password")), \
             patch("threads_scraper.api.app.KafkaPublisher"), \
             patch("pathlib.Path.read_text", side_effect=AssertionError("API must not read target files")):
            async with _lifespan(app):
                self.assertTrue(app.state.runtime.manager.is_running)
                self.assertIsNone(app.state.runtime.setup_problem)
        del app.state.runtime
