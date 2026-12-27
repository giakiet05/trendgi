"""Slow down after Facebook or the search engine pushed back, and recover step by step."""

from __future__ import annotations

import time
from collections.abc import Callable

MAX_FACTOR = 8.0
RECOVERY = 0.8
SEARCH_PAUSE_SECONDS = 3600.0
MAX_SEARCH_PAUSE_SECONDS = 6 * 3600.0


class Pace:
    """Scale the delay between targets: doubled by each throttled poll, eased by each clean one.

    The server already pauses the source after a throttled run. This keeps the polls after that pause
    gentler than the ones that caused it. It lives in memory, so a restart returns to the normal pace.
    """

    def __init__(self) -> None:
        """Start at the configured delays."""

        self.factor = 1.0

    def throttled(self) -> None:
        """Double the delays, up to ``MAX_FACTOR`` times the configured ones."""

        self.factor = min(MAX_FACTOR, self.factor * 2)

    def clean(self) -> None:
        """Move one step back towards the configured delays."""

        self.factor = max(1.0, self.factor * RECOVERY)


class SearchBreaker:
    """Stop keyword searches for a while after DuckDuckGo refused one, without stopping seeds."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        """Start closed (searches allowed).

        @param clock: Monotonic clock in seconds (injectable for tests).
        """

        self._clock = clock
        self._blocks = 0
        self._until: float | None = None

    @property
    def is_open(self) -> bool:
        """Tell whether searches must not be sent now."""

        return self._until is not None and self._clock() < self._until

    def blocked(self) -> None:
        """Pause searches for an hour, twice as long after each further block, at most six hours."""

        self._until = self._clock() + min(MAX_SEARCH_PAUSE_SECONDS, SEARCH_PAUSE_SECONDS * 2 ** self._blocks)
        self._blocks += 1

    def succeeded(self) -> None:
        """Forget earlier blocks after a search went through."""

        self._blocks, self._until = 0, None
