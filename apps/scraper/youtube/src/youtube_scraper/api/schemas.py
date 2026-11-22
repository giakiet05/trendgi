"""Reuse the established scraper HTTP contract without source-specific fields."""

from scraper_shared.api.schemas import (
    PollCommand,
    PollErrorPayload,
    PollResultPayload,
    PollSnapshot,
    PollState,
)

__all__ = ["PollCommand", "PollErrorPayload", "PollResultPayload", "PollSnapshot", "PollState"]
