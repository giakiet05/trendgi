"""Track monotonic YouTube target/poll budgets without depending on a browser runtime."""

from dataclasses import dataclass
import time

from youtube_scraper.errors import CrawlTimeoutError


@dataclass(frozen=True, slots=True)
class Deadline:
    """Hold an absolute monotonic deadline and the corresponding safe error code."""

    expires_at: float
    code: str = "POLL_TIMEOUT"

    @classmethod
    def after(cls, seconds: float) -> "Deadline":
        """Create a poll budget relative to the current monotonic clock."""

        return cls(time.monotonic() + seconds)

    def remaining(self) -> float:
        """Return positive remaining seconds or raise a budget-specific timeout."""

        value = self.expires_at - time.monotonic()
        if value <= 0:
            raise CrawlTimeoutError(self.code)
        return value

    def target(self, seconds: float) -> "Deadline":
        """Use the earlier per-target/global deadline without extending the poll."""

        expires_at = time.monotonic() + seconds
        return self if self.expires_at <= expires_at else Deadline(expires_at, "TARGET_TIMEOUT")

    def timeout(self, maximum: float) -> float:
        """Cap a request or sleep by its remaining collection budget."""

        return min(maximum, self.remaining())
