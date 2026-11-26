"""Internal routes to sign the service's own Chrome into Facebook through the noVNC viewer (ADR-0028)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Protocol

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from scraper_shared.logging import log_event
from trend_contracts import Source

from facebook_scraper.errors import BrowserError

session_router = APIRouter()


class SessionService(Protocol):
    """The two service operations the routes need."""

    def session_signed_in(self) -> bool:
        """Report whether the profile holds a signed-in session."""

    def open_login(self) -> bool:
        """Show the login page and wait for an operator."""


@dataclass
class LoginState:
    """Track the single login wait the service runs at a time.

    Attributes:
        service: Facebook service owning the browser.
        logger: Structured logger.
        state: ``idle``, ``waiting``, ``signed_in``, ``timed_out`` or ``failed``.
        task: Running wait, if any.
    """

    service: SessionService
    logger: logging.Logger
    state: str = "idle"
    task: asyncio.Task | None = field(default=None, repr=False)

    async def _run(self) -> None:
        """Run the blocking wait on a worker thread and record its outcome."""

        try:
            self.state = "signed_in" if await asyncio.to_thread(self.service.open_login) else "timed_out"
        except BrowserError as error:
            self.state = "failed"
            log_event(self.logger, logging.ERROR, "login_failed", source=Source.FACEBOOK, error_code=error.code)

    def start(self) -> bool:
        """Start a wait unless one is already running.

        @returns: True when a new wait started.
        """

        if self.task is not None and not self.task.done():
            return False
        self.state = "waiting"
        self.task = asyncio.get_running_loop().create_task(self._run())
        return True


def _login_state(request: Request) -> LoginState:
    """Return the login state the app lifespan attached."""

    return request.app.state.facebook_login


@session_router.get("/internal/session")
async def get_session(request: Request) -> JSONResponse:
    """Report whether the profile is signed in and the state of the current login wait.

    A running login wait holds the browser, so the cookie check is skipped and reported as unknown.
    """

    login = _login_state(request)
    if login.state == "waiting":
        return JSONResponse({"signed_in": None, "login": login.state})
    try:
        signed_in = await asyncio.to_thread(login.service.session_signed_in)
    except BrowserError as error:
        return JSONResponse({"signed_in": None, "login": login.state, "error_code": error.code},
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
    return JSONResponse({"signed_in": signed_in, "login": login.state})


@session_router.post("/internal/session/login")
async def start_login(request: Request) -> JSONResponse:
    """Open Facebook's login page in the service's Chrome window and wait in the background.

    The operator signs in through the noVNC viewer; poll ``GET /internal/session`` for the outcome.
    """

    login = _login_state(request)
    started = login.start()
    return JSONResponse({"login": login.state, "started": started},
                        status_code=status.HTTP_202_ACCEPTED if started else status.HTTP_409_CONFLICT)
