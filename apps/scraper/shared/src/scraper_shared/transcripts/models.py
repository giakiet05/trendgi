"""Define small injectable boundaries and safe errors for optional subtitles."""

from dataclasses import dataclass
from typing import Protocol

# Re-exported: the HTTP fetcher and the scraper tests import settings next to the error types.
from scraper_shared.transcripts.settings import TranscriptSettings as TranscriptSettings


class TranscriptError(Exception):
    """Carry a stable safe code without retaining request URLs or response bodies."""

    def __init__(self, code: str) -> None:
        """Accept a machine-readable error code; return no sensitive context."""

        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Track:
    """Hold ephemeral subtitle metadata; signed URLs must never be serialized."""

    url: str
    language: str | None
    is_generated: bool | None
    provenance: str
    format: str | None = None


class TextClient(Protocol):
    """Describe bounded text-only IO for platform adapters and offline fixtures."""

    def fetch(self, url: str, deadline: float, *, captions: bool = False,
              expected_format: str | None = None, post_body: dict | None = None) -> str:
        """Return bounded UTF-8 text or raise TranscriptError with a safe code."""


class TrackProvider(Protocol):
    """Discover existing tracks for the exact observed item without translating it."""

    def tracks(self, event: dict, metadata: dict, client: TextClient, deadline: float) -> list[Track]:
        """Return advertised tracks; raise TranscriptError on inaccessible metadata."""


def language_matches(observed: str | None, requested: str) -> bool:
    """Match Vietnamese two/three-letter locale codes without inferring spoken language."""

    aliases = {"vie": "vi", "eng": "en"}
    left = str(observed).replace("_", "-").split("-")[0].casefold()
    right = requested.replace("_", "-").split("-")[0].casefold()
    return aliases.get(left, left) == aliases.get(right, right)
