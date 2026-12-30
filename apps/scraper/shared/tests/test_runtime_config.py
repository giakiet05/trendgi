"""Verify runtime projections never expose process configuration or secrets."""

import json
import unittest
from dataclasses import dataclass
from types import SimpleNamespace

from fastapi import FastAPI, HTTPException
from scraper_shared.api.commands import OPTION_FIELDS, RuntimeOptions, runtime_defaults
from scraper_shared.api.routes import ApiRuntime, get_runtime_config, router
from trend_contracts import Source


@dataclass(frozen=True)
class Settings:
    """Provide distinct safe settings together with non-exportable attributes."""

    seed_limit: int = 100
    keyword_limit: int = 1000
    seed_timeout_seconds: float = 180
    keyword_timeout_seconds: float = 300
    poll_timeout_seconds: float = 3600
    delay_seconds: float = 4
    target_delay_min_seconds: float = 10
    target_delay_max_seconds: float = 30
    request_timeout_seconds: float = 30
    http_timeout_seconds: float = 20
    workers: int = 8
    limit_per_feed: int = 0
    download_images: bool = False
    fetch_transcript: bool = True
    fetch_comments: bool = False
    comments_per_target: int = 10
    comments_per_post: int = 20
    captcha_reload_rounds: int = 1
    api_key: str = "test-only-not-exported"
    kafka_bootstrap_servers: str = "not-exported"


class RuntimeConfigTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the private handler with every source and missing startup state."""

    async def test_http_wire_shape_for_all_sources(self) -> None:
        """Pass real ASGI routing and JSON serialization without network dependencies."""

        application = FastAPI()
        application.include_router(router)
        for source in Source:
            messages = []
            application.state.runtime = ApiRuntime(None, None, source, runtime_defaults=runtime_defaults(source, Settings()))

            async def receive() -> dict:
                """Provide an empty GET request body to the application."""

                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message: dict) -> None:
                """Capture status and serialized JSON emitted by the application."""

                messages.append(message)

            await application({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": "/internal/runtime-config", "raw_path": b"/internal/runtime-config", "query_string": b"", "headers": [], "client": ("127.0.0.1", 1234), "server": ("test", 80)}, receive, send)
            self.assertEqual(messages[0]["status"], 200)
            payload = json.loads(b"".join(message.get("body", b"") for message in messages))
            self.assertEqual(payload, {"source": str(source), "defaults": runtime_defaults(source, Settings())})

    async def test_safe_defaults_for_all_sources_without_readiness_dependencies(self) -> None:
        """Expose only mapped numbers even if browser credentials need attention."""

        for source in Source:
            with self.subTest(source=source):
                defaults = runtime_defaults(source, Settings())
                runtime = ApiRuntime(None, None, source, "credentials_missing", defaults)
                request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(runtime=runtime)))
                result = await get_runtime_config(request)
                self.assertEqual(set(result), {"source", "defaults"})
                self.assertEqual(set(result["defaults"]), set(OPTION_FIELDS[source]))
                self.assertNotIn("api_key", str(result))
                self.assertNotIn("kafka_bootstrap_servers", str(result))
                self.assertEqual(result["defaults"], defaults)
        self.assertEqual(runtime_defaults(Source.NEWS, Settings())["item_limit_per_feed"], 0)
        # The server sends the defaults back with every run, so the command must accept them.
        RuntimeOptions.model_validate(runtime_defaults(Source.NEWS, Settings()))

    async def test_missing_startup_defaults_return_unavailable(self) -> None:
        """Reject incomplete runtime state instead of supplying guessed values."""

        for state in (SimpleNamespace(), SimpleNamespace(runtime=ApiRuntime(None, None, Source.NEWS))):
            request = SimpleNamespace(app=SimpleNamespace(state=state))
            with self.assertRaises(HTTPException) as error:
                await get_runtime_config(request)
            self.assertEqual(error.exception.status_code, 503)

    def test_missing_setting_fails_instead_of_returning_partial_defaults(self) -> None:
        """A malformed startup object cannot silently become a partial projection."""

        with self.assertRaises(AttributeError):
            runtime_defaults(Source.NEWS, object())
