"""Attach optional subtitle outcomes without losing successfully observed source items."""

import json
import logging
import time
from datetime import datetime, timezone
from typing import Callable

from scraper_shared.logging import log_event
from scraper_shared.transcripts.models import (
    TextClient,
    TrackProvider,
    TranscriptError,
    TranscriptSettings,
    language_matches,
)
from scraper_shared.transcripts.parsing import parse_subtitles

ACCESS_FAILURES = {"ACCESS_DENIED", "RATE_LIMITED", "LOGIN_REQUIRED", "CHALLENGE"}
# Local payload limits describe one item, not loss of access to an entire source.
ITEM_FAILURES = {"VIDEO_UNAVAILABLE", "VIDEO_PRIVATE", "RESOURCE_TOO_LARGE", "EVENT_TOO_LARGE",
                 "TOO_MANY_SEGMENTS"}


class TranscriptEnricher:
    """Own poll-local deduplication and an optional-enrichment circuit breaker."""

    def __init__(self, provider: TrackProvider, client: TextClient, settings: TranscriptSettings,
                 logger: logging.Logger) -> None:
        """Bind injected IO/provider/settings; initialization performs no network operations."""

        self.provider, self.client, self.settings, self.logger = provider, client, settings, logger
        self._seen: set[str] = set()
        self._stopped: str | None = None
        self._failures = 0

    def enrich(self, event: dict, metadata: dict, deadline: float) -> None:
        """Attach combined text or a safe outcome; keep original text and metrics untouched."""

        if "transcript" in event["content"]:
            return
        result = {"status": "SKIPPED", "language": None, "is_generated": None, "provenance": None,
                  "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                  "text": None, "error_code": None}
        event["content"]["transcript"] = result
        identity = event["external_id"]
        if not self.settings.enabled:
            result["error_code"] = "DISABLED"
        elif self._stopped:
            result["error_code"] = "CIRCUIT_OPEN_" + self._stopped
        elif identity in self._seen:
            result["error_code"] = "DUPLICATE_OBSERVATION"
        elif deadline - time.monotonic() <= self.settings.deadline_reserve_seconds:
            # Reserve time to publish metadata already collected near the target deadline.
            result["error_code"] = "BUDGET_EXHAUSTED"
        else:
            self._seen.add(identity)
            try:
                self._acquire(event, metadata, min(deadline - self.settings.deadline_reserve_seconds,
                                                  time.monotonic() + self.settings.timeout_seconds), result)
                self._failures = 0
            except TranscriptError as error:
                result.update(status="FAILED", error_code=error.code, text=None)
                if error.code in ITEM_FAILURES:
                    self._failures = 0
                else:
                    self._failures += 1
                    if error.code in ACCESS_FAILURES or self._failures >= self.settings.failure_threshold:
                        self._stopped = error.code
        log_event(self.logger, logging.WARNING if result["status"] == "FAILED" else logging.DEBUG,
                  "transcript_observed", source=event["source"], target_id=identity,
                  error_code=result["error_code"] or result["status"])

    def _acquire(self, event: dict, metadata: dict, deadline: float, result: dict) -> None:
        """Select one matching-language track and parse it; never translate or silently truncate text."""

        tracks = self.provider.tracks(event, metadata, self.client, deadline)
        if not tracks:
            result["status"] = "NO_TRACKS_OBSERVED"
            return
        matches = [track for track in tracks if language_matches(track.language, self.settings.language)]
        if not matches:
            result["status"] = "LANGUAGE_UNAVAILABLE"
            return
        track = sorted(matches, key=lambda item: (
            self.settings.prefer_manual and item.is_generated is not False,
            self.settings.prefer_manual and item.is_generated is True,
            item.format != self.settings.preferred_format,
        ))[0]
        result.update(language=track.language, is_generated=track.is_generated, provenance=track.provenance)
        payload = self.client.fetch(track.url, deadline, captions=True, expected_format=track.format)
        segments = parse_subtitles(payload, max_segments=self.settings.max_segments)
        # Cues remain transient for parsing/deduplication; Kafka stores only combined text.
        text = "\n".join(segment["text"] for index, segment in enumerate(segments)
                         if index == 0 or segment["text"] != segments[index - 1]["text"])
        result.update(status="SUCCESS", text=text)
        # Keep enriched records comfortably below Kafka's default one-MiB message ceiling.
        if len(json.dumps(event, ensure_ascii=False, allow_nan=False).encode()) > self.settings.max_event_bytes:
            raise TranscriptError("EVENT_TOO_LARGE")


def make_transcript_factory(provider: TrackProvider, settings: TranscriptSettings,
                            logger: logging.Logger) -> Callable[[], TranscriptEnricher]:
    """Compose fresh poll-local clients/state around a configuration validated at startup."""

    from scraper_shared.transcripts.http import SubtitleHttpClient

    def create() -> TranscriptEnricher:
        """Return an independent enricher without rereading environment or contacting sources."""

        return TranscriptEnricher(provider, SubtitleHttpClient(settings), settings, logger)

    return create
