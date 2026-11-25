"""Expose safe browser failure codes without page, cookie, or login payloads."""

from scraper_shared.api.worker import PollExecutionError
from trend_contracts import RawPostEvent


class BrowserError(PollExecutionError):
    """Carry an actionable source failure and any observations collected before it."""

    code = "BROWSER_FAILED"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        """Bind a safe message, optional stable code, and an initially empty partial result."""

        super().__init__(message)
        if code is not None:
            self.code = code
        self.events: list[RawPostEvent] = []


class ChallengeRequiredError(BrowserError):
    """Report a challenge that neither the solver API nor a human cleared in time."""

    code = "CHALLENGE_REQUIRED"


class AuthRequiredError(BrowserError):
    """Require manual login instead of retrying an unexpected authentication wall."""

    code = "AUTH_REQUIRED"


class RateLimitedError(BrowserError):
    """Expose explicit source rate limiting and an optional server retry delay."""

    code = "RATE_LIMITED"

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        """Carry a parsed server wait without retaining response headers or URLs."""

        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class SearchResultsUnverifiedError(BrowserError):
    """Stop a poll whose consecutive empty/unobserved targets could not be verified."""

    code = "SEARCH_RESULTS_UNVERIFIED"


class AccessDeniedError(BrowserError):
    """Stop the poll immediately after an explicit HTTP 403 denial."""

    code = "ACCESS_DENIED_HTTP_403"


class TargetUnavailableError(BrowserError):
    """Report incomplete or inaccessible target data without calling it an empty success."""

    code = "TARGET_UNAVAILABLE"


class CrawlTimeoutError(BrowserError):
    """Identify the expired budget while retaining partial observations."""

    def __init__(self, code: str) -> None:
        """Set TARGET_TIMEOUT or POLL_TIMEOUT without including browser diagnostics."""

        super().__init__("TikTok collection exceeded its configured time budget", code=code)
