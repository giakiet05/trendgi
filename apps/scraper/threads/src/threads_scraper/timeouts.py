"""Bound synchronous browser collection using monotonic target and poll deadlines."""

from dataclasses import dataclass
import time

from playwright.sync_api import Page

from threads_scraper.errors import CrawlTimeoutError


@dataclass(frozen=True, slots=True)
class Deadline:
    """Represent an absolute monotonic deadline and its safe timeout error code."""

    expires_at: float
    code: str = "POLL_TIMEOUT"

    @classmethod
    def after(cls, seconds: float, code: str = "POLL_TIMEOUT") -> "Deadline":
        """Create a deadline relative to now; callers validate positive durations."""

        return cls(time.monotonic() + seconds, code)

    def remaining(self) -> float:
        """Return remaining seconds or raise CrawlTimeoutError when exhausted."""

        seconds = self.expires_at - time.monotonic()
        if seconds <= 0:
            raise CrawlTimeoutError(self.code)
        return seconds

    def target(self, seconds: float) -> "Deadline":
        """Use the earlier target/poll deadline while retaining the correct stop code."""

        expires_at = time.monotonic() + seconds
        return self if self.expires_at <= expires_at else Deadline(expires_at, "TARGET_TIMEOUT")

    def timeout(self, maximum: float) -> float:
        """Bound one blocking operation to the remaining collection budget."""

        return min(maximum, self.remaining())

    def wait(self, page: Page, seconds: float) -> None:
        """Wait within the remaining budget and raise on expiration, not in a background task."""

        page.wait_for_timeout(self.timeout(seconds) * 1000)
        self.remaining()
