"""Coordinate cooperative poll control without moving browser work across threads."""

import time
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Condition
from typing import Callable, Iterator


class PollCancelled(Exception):
    """Unwind collection at a safe point; callers must flush completed items."""


class ControlConflict(ValueError):
    """Reject stale control revisions and invalid lifecycle transitions."""


_deferred: ContextVar[bool] = ContextVar("poll_control_deferred", default=False)

_current: ContextVar["PollControl | None"] = ContextVar("poll_control", default=None)


class PollControl:
    """Serialize control requests and snapshots; only the collector acknowledges pause."""

    def __init__(self, notify: Callable[[], None] = lambda: None) -> None:
        """Initialize a queued execution and an optional thread-safe change notifier."""
        self.condition = Condition()
        self.state = "QUEUED"
        self.revision = 1
        self.control_revision = 0
        self.action: str | None = None
        self.paused_seconds = 0.0
        self._paused_at: float | None = None
        self._notify = notify

    def _state(self, value: str) -> None:
        """Advance the ordered snapshot and notify waiters while holding the lock."""
        self.state = value
        self.revision += 1
        self.condition.notify_all()
        self._notify()

    def request(self, action: str, revision: int) -> None:
        """Accept a newer control revision or replay the same last action."""
        with self.condition:
            if revision == self.control_revision and action == self.action:
                return
            allowed = {"pause": {"RUNNING"}, "resume": {"PAUSED"},
                       "cancel": {"QUEUED", "RUNNING", "PAUSE_REQUESTED", "PAUSED", "RESUME_REQUESTED"}}
            if revision <= self.control_revision or self.state not in allowed.get(action, set()):
                raise ControlConflict("Control revision or execution state conflicts")
            self.control_revision, self.action = revision, action
            self._state({"pause": "PAUSE_REQUESTED", "resume": "RESUME_REQUESTED", "cancel": "CANCEL_REQUESTED"}[action])

    def start(self) -> None:
        """Start a queued poll unless cancellation was already accepted."""
        with self.condition:
            if self.state == "CANCEL_REQUESTED":
                raise PollCancelled()
            self._state("RUNNING")

    def checkpoint(self) -> None:
        """Park the owner thread while paused, or unwind on cancellation."""
        with self.condition:
            if self.state == "PAUSE_REQUESTED":
                self._paused_at = time.monotonic()
                self._state("PAUSED")
            while self.state == "PAUSED":
                self.condition.wait()
            if self._paused_at is not None:
                self.paused_seconds += time.monotonic() - self._paused_at
                self._paused_at = None
            if self.state == "CANCEL_REQUESTED":
                raise PollCancelled()
            if self.state == "RESUME_REQUESTED":
                self._state("RUNNING")

    def finish(self, state: str) -> None:
        """Record the real terminal outcome even if a late request was accepted."""
        with self.condition:
            self._state(state)

    def shutdown(self) -> None:
        """Wake a parked poll and cancel accepted work during process shutdown."""
        with self.condition:
            if self.state in {"QUEUED", "RUNNING", "PAUSE_REQUESTED", "PAUSED", "RESUME_REQUESTED"}:
                self._state("CANCEL_REQUESTED")

    @contextmanager
    def bind(self) -> Iterator[None]:
        """Bind this execution on the collector's actual owner thread, restoring on exit."""
        token = _current.set(self)
        try:
            yield
        finally:
            _current.reset(token)


def current_control() -> PollControl | None:
    """Return the execution bound to this thread/context, or None for standalone calls."""
    return _current.get()


def checkpoint() -> None:
    """Check the current run without changing standalone collector behavior."""
    control = current_control()
    if control is not None and not _deferred.get():
        control.checkpoint()


def paused_seconds() -> float:
    """Return accumulated acknowledged pause time for the current execution."""
    control = current_control()
    return control.paused_seconds if control is not None else 0.0


def controlled_sleep(seconds: float, fallback: Callable[[float], None] = time.sleep) -> None:
    """Wait interruptibly, retaining the unspent delay across pause/resume."""
    control = current_control()
    if control is None or _deferred.get():
        fallback(seconds)
        return
    remaining = seconds
    while remaining > 0:
        control.checkpoint()
        with control.condition:
            if control.state != "RUNNING":
                continue
            started = time.monotonic()
            control.condition.wait(timeout=remaining)
            remaining -= time.monotonic() - started
    control.checkpoint()


@contextmanager
def finish_item() -> Iterator[None]:
    """Defer control during one bounded item operation so its completed data survives cancel."""
    token = _deferred.set(True)
    try:
        yield
    finally:
        _deferred.reset(token)
