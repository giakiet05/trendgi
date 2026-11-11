"""Turn SIGTERM/SIGINT into an exception so a run records its failure and releases the lock."""

from __future__ import annotations

import signal
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

_HANDLED = (signal.SIGTERM, signal.SIGINT)


class ProcessInterrupted(Exception):
    """The process received a termination signal during a run.

    Subclasses Exception (unlike KeyboardInterrupt) so the execution service's
    failure path records the attempt as FAILED and releases the run lock.

    Attributes:
        signal_number: Received signal.
    """

    def __init__(self, signal_number: int) -> None:
        """Store the signal and build a readable message.

        Args:
            signal_number: Received signal number.
        """

        self.signal_number = signal_number
        super().__init__(f"interrupted by {signal.Signals(signal_number).name}")


class _State:
    """Process-wide signal bookkeeping (signals are only handled in the main thread)."""

    received: int | None = None
    defer_depth = 0
    pending = False


def received_signal() -> int | None:
    """Return the signal received in the most recent `interruptible` block, if any.

    The value survives leaving the block so callers that catch the exception
    outside it can still classify it; entering a new block resets it.
    """

    return _State.received


def effective_error(error: Exception) -> Exception:
    """Return ProcessInterrupted when a signal caused `error`, otherwise `error` itself.

    Libraries such as py4j catch the exception raised by the handler and re-raise
    their own error type; this restores the real cause for recording.

    Args:
        error: Exception observed by the caller.

    Returns:
        The cause to record.
    """

    if _State.received is not None and not isinstance(error, ProcessInterrupted):
        return ProcessInterrupted(_State.received)
    return error


def _stop_listening() -> None:
    """Ignore further signals so cleanup after the first one can finish."""

    for handled in _HANDLED:
        signal.signal(handled, signal.SIG_IGN)


@contextmanager
def interruptible() -> Iterator[None]:
    """Raise ProcessInterrupted in the main thread on SIGTERM/SIGINT while active.

    A blocking call (e.g. waiting for a Spark job) is interrupted because the
    handler raises. Previous handlers are restored on exit. SIGKILL cannot be handled.

    Returns:
        Context manager.
    """

    def handle(signal_number: int, _frame: FrameType | None) -> None:
        """Record the signal; raise now unless inside a `signals_deferred` section."""

        _State.received = signal_number
        if _State.defer_depth:
            _State.pending = True
            return
        _stop_listening()
        raise ProcessInterrupted(signal_number)

    _State.received, _State.pending, _State.defer_depth = None, False, 0
    previous = {handled: signal.signal(handled, handle) for handled in _HANDLED}
    try:
        yield
    finally:
        for handled, handler in previous.items():
            signal.signal(handled, handler)


@contextmanager
def signals_deferred() -> Iterator[None]:
    """Postpone a signal until a non-interruptible section finishes, then raise it.

    Used around Spark session startup: interrupting PySpark's gateway launch
    deletes its connection-info directory and leaves an orphan JVM behind.

    Returns:
        Context manager; raises ProcessInterrupted on exit if a signal arrived.
    """

    _State.defer_depth += 1
    try:
        yield
    finally:
        _State.defer_depth -= 1
        if _State.defer_depth == 0 and _State.pending:
            _State.pending = False
            _stop_listening()
            raise ProcessInterrupted(_State.received)
