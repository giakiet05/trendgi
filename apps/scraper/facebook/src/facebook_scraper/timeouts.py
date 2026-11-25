"""Bound synchronous browser collection using monotonic target and poll deadlines."""

import time
from dataclasses import dataclass, field
from typing import Protocol

from scraper_shared.control import checkpoint, controlled_sleep, paused_seconds

from facebook_scraper.errors import CrawlTimeoutError


class Waiter(Protocol):
    """Describe the page method used to wait without blocking the browser's event loop."""

    def wait_for_timeout(self, timeout: float) -> None:
        """Wait for the given number of milliseconds."""


@dataclass(frozen=True, slots=True)
class Deadline:
    """Represent an absolute monotonic deadline and its safe timeout error code."""

    base_expires_at: float
    pause_origin: float = field(default_factory=paused_seconds, init=False)
    code: str = "POLL_TIMEOUT"

    @property
    def expires_at(self) -> float:
        """Translate the stored deadline by acknowledged pause time only."""

        return self.base_expires_at + paused_seconds() - self.pause_origin

    @classmethod
    def after(cls, seconds: float, code: str = "POLL_TIMEOUT") -> "Deadline":
        """Create a deadline relative to now.

        @param seconds: Positive duration validated by the caller.
        @param code: Error code raised on expiry.
        @returns: A new deadline.
        """

        return cls(time.monotonic() + seconds, code)

    def remaining(self) -> float:
        """Return remaining seconds after honoring pause/cancel control.

        @returns: Seconds left before expiry.
        @raises CrawlTimeoutError: When the deadline has passed.
        """

        checkpoint()
        seconds = self.expires_at - time.monotonic()
        if seconds <= 0:
            raise CrawlTimeoutError(self.code)
        return seconds

    def target(self, seconds: float) -> "Deadline":
        """Use the earlier target/poll deadline while retaining the correct stop code.

        @param seconds: Target budget.
        @returns: This deadline or a shorter TARGET_TIMEOUT deadline.
        """

        expires_at = time.monotonic() + seconds
        return self if self.expires_at <= expires_at else Deadline(expires_at, "TARGET_TIMEOUT")

    def timeout(self, maximum: float) -> float:
        """Bound one blocking operation to the remaining collection budget.

        @param maximum: Upper bound in seconds.
        @returns: The smaller of the bound and the remaining budget.
        """

        return min(maximum, self.remaining())

    def wait(self, page: Waiter, seconds: float) -> None:
        """Wait within the remaining budget on the page's own loop and raise on expiration.

        @param page: Object exposing ``wait_for_timeout`` in milliseconds.
        @param seconds: Requested wait.
        @raises CrawlTimeoutError: When the budget is exhausted.
        """

        controlled_sleep(self.timeout(seconds), lambda duration: page.wait_for_timeout(duration * 1000))
        self.remaining()
