"""Expose safe browser failure codes without page, cookie or URL payloads."""

from scraper_shared.api.worker import PollExecutionError
from trend_contracts import RawPostEvent


class BrowserError(PollExecutionError):
    """Carry an actionable source failure and any observations collected before it."""

    code = "BROWSER_FAILED"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        """Bind a safe message, optional stable code, and an initially empty partial result.

        @param message: Human-readable message without page content.
        @param code: Optional stable error code overriding the class default.
        """

        super().__init__(message)
        if code is not None:
            self.code = code
        self.events: list[RawPostEvent] = []


class AuthRequiredError(BrowserError):
    """Report a login or checkpoint redirect; the scraper never logs in, so the poll stops."""

    code = "AUTH_REQUIRED"


class RateLimitedError(BrowserError):
    """Report explicit throttling by Facebook or the search engine; the poll stops without retry."""

    code = "RATE_LIMITED"


class AccountRestrictedError(BrowserError):
    """Stop the poll for an account restriction without repeatedly visiting more targets."""

    code = "ACCOUNT_RESTRICTED"


class TargetUnavailableError(BrowserError):
    """Report an inaccessible or unparseable target without calling it an empty success."""

    code = "TARGET_UNAVAILABLE"


class CrawlTimeoutError(BrowserError):
    """Identify the expired budget while retaining partial observations."""

    def __init__(self, code: str) -> None:
        """Set TARGET_TIMEOUT or POLL_TIMEOUT without including browser diagnostics.

        @param code: ``TARGET_TIMEOUT`` or ``POLL_TIMEOUT``.
        """

        super().__init__("Facebook collection exceeded its configured time budget", code=code)
