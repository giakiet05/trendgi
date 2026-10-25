"""Define safe collection failures exposed through poll status and logs."""

from scraper_shared.api.worker import PollExecutionError
from trend_contracts import RawPostEvent


class BrowserError(PollExecutionError):
    """Report a browser operation failure without leaking page or login payloads."""

    code = "BROWSER_FAILED"


class AuthRequiredError(BrowserError):
    """Require login credentials or manual recovery of an expired session."""

    code = "AUTH_REQUIRED"


class ChallengeRequiredError(BrowserError):
    """Require the account owner to complete a platform security challenge."""

    code = "CHALLENGE_REQUIRED"


class RateLimitedError(BrowserError):
    """Stop collection when the source explicitly reports HTTP rate limiting."""

    code = "RATE_LIMITED"


class TargetUnavailableError(BrowserError):
    """Report an inaccessible or unparseable profile without treating it as empty."""

    code = "TARGET_UNAVAILABLE"


class CrawlTimeoutError(BrowserError):
    """Carry a safe deadline code and already-collected observations to the service."""

    def __init__(self, code: str) -> None:
        """Identify an expired target or poll budget without exposing browser details."""

        super().__init__("Threads collection exceeded its configured time budget")
        self.code = code
        self.events: list[RawPostEvent] = []
