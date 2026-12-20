"""Verify Threads noVNC session routes and /auth_platform/codeentry challenge detection."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import unittest
from types import SimpleNamespace

from threads_scraper.api.session import LoginState, get_session, start_login
from threads_scraper.browser import check_page_access
from threads_scraper.errors import BrowserError, ChallengeRequiredError


class FakeLocator:
    """Minimal locator double reporting zero matching elements."""

    def count(self) -> int:
        """Return zero elements."""

        return 0


class FakeSessionService:
    """Controllable session double for testing GET /internal/session and POST /internal/session/login."""

    def __init__(self, *, signed_in: bool = False, login_result: bool = True, fail: bool = False) -> None:
        """Configure signed-in state and login wait outcome."""

        self.signed_in = signed_in
        self.login_result = login_result
        self.fail = fail
        self.gate = threading.Event()
        self.gate.set()

    def session_signed_in(self) -> bool:
        """Return configured signed-in status or raise BrowserError."""

        if self.fail:
            raise BrowserError("session probe failed")
        return self.signed_in

    def open_login(self) -> bool:
        """Wait for gate release, then return configured outcome or raise BrowserError."""

        self.gate.wait(timeout=2.0)
        if self.fail:
            raise BrowserError("login failed")
        if self.login_result:
            self.signed_in = True
        return self.login_result


def _fake_request(login_state: LoginState) -> SimpleNamespace:
    """Build a minimal FastAPI Request stub carrying app.state.threads_login."""

    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(threads_login=login_state)))


class ThreadsSessionTests(unittest.IsolatedAsyncioTestCase):
    """Exercise checkpoint URL classification and internal noVNC session endpoints."""

    def test_auth_platform_codeentry_raises_challenge_required(self) -> None:
        """Treat Meta email codeentry checkpoint URLs as CHALLENGE_REQUIRED."""

        page = SimpleNamespace(
            url="https://www.instagram.com/auth_platform/codeentry/?encrypted_context=abc",
            locator=lambda _selector: FakeLocator(),
        )
        with self.assertRaises(ChallengeRequiredError):
            check_page_access(page)

    async def test_session_routes_lifecycle_and_conflict(self) -> None:
        """Report idle -> waiting -> signed_in and reject concurrent login waits with 409."""

        service = FakeSessionService(signed_in=False, login_result=True)
        service.gate.clear()
        state = LoginState(service, logging.getLogger("test.threads.session"))
        request = _fake_request(state)

        idle = await get_session(request)
        self.assertEqual(idle.status_code, 200)
        self.assertEqual(json.loads(idle.body), {"signed_in": False, "login": "idle"})

        started = await start_login(request)
        self.assertEqual(started.status_code, 202)
        self.assertEqual(json.loads(started.body), {"login": "waiting", "started": True})

        conflict = await start_login(request)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(json.loads(conflict.body), {"login": "waiting", "started": False})

        waiting = await get_session(request)
        self.assertEqual(waiting.status_code, 200)
        self.assertEqual(json.loads(waiting.body), {"signed_in": None, "login": "waiting"})

        service.gate.set()
        assert state.task is not None
        await asyncio.wait_for(state.task, timeout=2.0)

        done = await get_session(request)
        self.assertEqual(done.status_code, 200)
        self.assertEqual(json.loads(done.body), {"signed_in": True, "login": "signed_in"})


if __name__ == "__main__":
    unittest.main()
