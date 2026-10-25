"""Define safe YouTube failures and retain partial observations on interrupted targets."""

from scraper_shared.api.worker import PollExecutionError
from trend_contracts import RawPostEvent


class YouTubeError(PollExecutionError):
    """Expose a stable failure code without retaining credential-bearing HTTP errors."""

    code = "API_REQUEST_FAILED"

    def __init__(self, message: str = "YouTube API request failed", *, code: str | None = None) -> None:
        """Initialize a safe message, optional reason code, and partial target data."""

        super().__init__(message)
        if code is not None:
            self.code = code
        self.events: list[RawPostEvent] = []


class TargetUnavailableError(YouTubeError):
    """Fail one target without preventing other configured targets from running."""

    code = "TARGET_UNAVAILABLE"


class CrawlTimeoutError(YouTubeError):
    """Identify an expired target or poll deadline with a safe explicit code."""

    def __init__(self, code: str) -> None:
        """Record the exhausted budget without including request URLs or keys."""

        super().__init__("YouTube collection exceeded its configured time budget", code=code)
