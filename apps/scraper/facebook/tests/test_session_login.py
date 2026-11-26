"""Signing the service's own Chrome in through the viewer: wait_for_session, service methods and routes (ADR-0028)."""

from __future__ import annotations

import asyncio
import json
import logging
import unittest
from types import SimpleNamespace

from facebook_scraper.api.session import LoginState, get_session, start_login
from facebook_scraper.browser import LOGIN_URL, wait_for_session
from facebook_scraper.errors import BrowserError
from facebook_scraper.service import FacebookScraperService
from facebook_scraper.timeouts import Deadline

LOGGER = logging.getLogger("test")


class FakeContext:
    """Cookie jar whose c_user cookie appears after a number of checks, like a real sign-in."""

    def __init__(self, page: "FakePage", signed_in_after: int | None) -> None:
        """Start signed out; sign in on the given check (None: never)."""

        self.page = page
        self.checks = 0
        self.signed_in_after = signed_in_after

    def cookies(self, url: str) -> list[dict]:
        """Return the cookie jar of facebook.com; signing in also leaves the login page, as Facebook redirects."""

        self.checks += 1
        if self.signed_in_after is not None and self.checks > self.signed_in_after:
            if self.page.url == LOGIN_URL:
                self.page.url = "https://www.facebook.com/"
            return [{"name": "c_user", "value": "1000"}]
        return [{"name": "datr", "value": "x"}]


class FakePage:
    """Page that records navigations and never really waits."""

    def __init__(self, signed_in_after: int | None) -> None:
        """Bind a cookie jar."""

        self.context = FakeContext(self, signed_in_after)
        self.url = "about:blank"
        self.visited: list[str] = []

    def goto(self, url: str, **kwargs) -> None:
        """Record the navigation."""

        self.visited.append(url)
        self.url = url

    def is_closed(self) -> bool:
        """The window stays open."""

        return False

    def wait_for_timeout(self, milliseconds: float) -> None:
        """Return immediately."""


class WaitForSessionTests(unittest.TestCase):
    """The wait opens the login page and returns once the c_user cookie appears."""

    def test_signed_in_after_a_few_checks(self) -> None:
        """A signed-out profile is sent to the login page and the wait ends when the cookie appears."""

        page = FakePage(signed_in_after=3)
        self.assertTrue(wait_for_session(page, Deadline.after(5), LOGGER, navigation_seconds=5, poll_seconds=0))
        self.assertEqual(page.visited, [LOGIN_URL])

    def test_already_signed_in_does_not_navigate(self) -> None:
        """An existing session returns at once and leaves the current page alone."""

        page = FakePage(signed_in_after=0)
        self.assertTrue(wait_for_session(page, Deadline.after(5), LOGGER, navigation_seconds=5, poll_seconds=0))
        self.assertEqual(page.visited, [])

    def test_timeout_without_session(self) -> None:
        """No session before the deadline returns False."""

        page = FakePage(signed_in_after=None)
        self.assertFalse(wait_for_session(page, Deadline.after(0.05), LOGGER, navigation_seconds=5, poll_seconds=0.01))


class FakeRuntime:
    """Run operations on one fake page."""

    def __init__(self, page: FakePage) -> None:
        """Bind the page."""

        self.page = page

    def start(self) -> None:
        """Nothing to start."""

    def run(self, budget, operation):
        """Run the operation on the page."""

        return operation(self.page)

    def close(self) -> None:
        """Nothing to close."""


def make_service(page: FakePage) -> FacebookScraperService:
    """Build a service on a fake runtime with short timeouts."""

    settings = SimpleNamespace(browser_timeout_seconds=5, login_timeout_seconds=0.2)
    return FacebookScraperService(settings, {}, publisher=None, logger=LOGGER, browser_runtime=FakeRuntime(page))


class ServiceLoginTests(unittest.TestCase):
    """The service checks and opens the login on its own runtime."""

    def test_session_signed_in_and_open_login(self) -> None:
        """open_login waits for the session; session_signed_in reflects the cookie jar."""

        page = FakePage(signed_in_after=2)
        service = make_service(page)
        self.assertFalse(service.session_signed_in())
        self.assertTrue(service.open_login())
        self.assertTrue(service.session_signed_in())


class FakeSessionService:
    """Service double for the routes."""

    def __init__(self, *, signed_in: bool, login_result: bool = True, fail: bool = False) -> None:
        """Script the answers."""

        self.signed_in = signed_in
        self.login_result = login_result
        self.fail = fail

    def session_signed_in(self) -> bool:
        """Return the scripted state or fail."""

        if self.fail:
            raise BrowserError("Chrome is gone")
        return self.signed_in

    def open_login(self) -> bool:
        """Return the scripted outcome and sign in when it succeeds."""

        self.signed_in = self.login_result
        return self.login_result


def request_for(login: LoginState) -> SimpleNamespace:
    """Return a request-like object carrying the login state on app.state."""

    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(facebook_login=login)))


def body(response) -> dict:
    """Decode a JSONResponse body."""

    return json.loads(response.body)


class SessionRouteTests(unittest.TestCase):
    """GET /internal/session and POST /internal/session/login."""

    def test_login_flow(self) -> None:
        """Starting a login returns 202, a second start conflicts while it runs, then the session is reported."""

        async def scenario() -> list:
            login = LoginState(FakeSessionService(signed_in=False), LOGGER)
            request = request_for(login)
            before = await get_session(request)
            first = await start_login(request)
            second = await start_login(request)
            await login.task
            after = await get_session(request)
            return [before, first, second, after]

        before, first, second, after = asyncio.run(scenario())
        self.assertEqual(body(before), {"signed_in": False, "login": "idle"})
        self.assertEqual((first.status_code, body(first)), (202, {"login": "waiting", "started": True}))
        self.assertEqual(second.status_code, 409)
        self.assertEqual(body(after), {"signed_in": True, "login": "signed_in"})

    def test_timed_out_and_browser_failure(self) -> None:
        """A login without a session reports timed_out; an unreachable browser answers 503."""

        async def scenario() -> list:
            login = LoginState(FakeSessionService(signed_in=False, login_result=False), LOGGER)
            await start_login(request_for(login))
            await login.task
            timed_out = await get_session(request_for(login))
            broken = await get_session(request_for(LoginState(FakeSessionService(signed_in=False, fail=True), LOGGER)))
            return [timed_out, broken]

        timed_out, broken = asyncio.run(scenario())
        self.assertEqual(body(timed_out), {"signed_in": False, "login": "timed_out"})
        self.assertEqual(broken.status_code, 503)
        self.assertEqual(body(broken)["error_code"], "BROWSER_FAILED")


if __name__ == "__main__":
    unittest.main()
