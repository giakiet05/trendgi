"""Find TikTok subtitleInfos without navigating away from active browser discovery."""

import json
import logging
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable

from scraper_shared.transcripts.enrichment import (
    TranscriptEnricher,
    make_transcript_factory,
)
from scraper_shared.transcripts.models import (
    TextClient,
    Track,
    TranscriptError,
    TranscriptSettings,
)
from scraper_shared.transcripts.settings import environment_settings


class DetailScript(HTMLParser):
    """Read only the known public JSON script, without executing page JavaScript."""

    def __init__(self) -> None:
        """Initialize a bounded-page script accumulator; return no external resources."""

        super().__init__(convert_charrefs=False)
        self.active = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Capture only the TikTok hydration script selected by its exact ID."""

        if tag == "script":
            self.active = dict(attrs).get("id") == "__UNIVERSAL_DATA_FOR_REHYDRATION__"

    def handle_endtag(self, tag: str) -> None:
        """Stop collecting at the end of each script element."""

        if tag == "script":
            self.active = False

    def handle_data(self, data: str) -> None:
        """Retain matching JSON text only; the owning HTTP client caps page bytes."""

        if self.active:
            self.parts.append(data)


def item_tracks(item: dict, identity: str) -> list[Track]:
    """Read explicitly observed subtitle metadata; missing fields raise an inconclusive error."""

    if str(item.get("id")) != identity:
        raise TranscriptError("VIDEO_ID_MISMATCH")
    video = item.get("video")
    if not isinstance(video, dict) or "subtitleInfos" not in video:
        raise TranscriptError("METADATA_UNAVAILABLE")
    entries = video["subtitleInfos"]
    if not isinstance(entries, list):
        raise TranscriptError("METADATA_PARSE_ERROR")
    tracks = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("Url"), str) or not isinstance(entry.get("LanguageCodeName"), str):
            raise TranscriptError("METADATA_PARSE_ERROR")
        format_name = entry.get("Format")
        tracks.append(Track(entry["Url"], entry["LanguageCodeName"], None, "tiktok_web_subtitle_infos",
                            format_name.lower() if isinstance(format_name, str) else None))
    return tracks


@dataclass(frozen=True, slots=True)
class TikTokTracks:
    """Reuse captured metadata first; optionally fetch a bounded public detail page."""

    detail_fallback_enabled: bool = True

    def __post_init__(self) -> None:
        """Require an explicit boolean fallback policy before any source request."""

        if type(self.detail_fallback_enabled) is not bool:
            raise ValueError("DETAIL_FALLBACK_ENABLED must be boolean")

    def tracks(self, event: dict, metadata: dict, client: TextClient, deadline: float) -> list[Track]:
        """Return exact item's advertised tracks or raise a safe access/metadata error."""

        identity = event["external_id"]
        if isinstance(metadata.get("video"), dict) and "subtitleInfos" in metadata["video"]:
            return item_tracks(metadata, identity)
        if not self.detail_fallback_enabled:
            raise TranscriptError("METADATA_UNAVAILABLE")
        page = client.fetch(event["url"], deadline)
        reader = DetailScript()
        reader.feed(page)
        reader.close()
        if not reader.parts:
            challenge = re.search(r'<script[^>]+id=["\x27]cs["\x27]', page) or "please wait" in page.casefold()
            raise TranscriptError("CHALLENGE" if challenge else "METADATA_UNAVAILABLE")
        try:
            detail = json.loads("".join(reader.parts))["__DEFAULT_SCOPE__"]["webapp.video-detail"]
            if detail.get("statusCode"):
                raise TranscriptError("VIDEO_UNAVAILABLE")
            return item_tracks(detail["itemInfo"]["itemStruct"], identity)
        except (ValueError, TypeError, AttributeError, KeyError):
            raise TranscriptError("METADATA_PARSE_ERROR") from None


def transcript_factory_from_environment() -> Callable[[], TranscriptEnricher]:
    """Validate environment at startup; keep poll-local state and browser recovery independent."""

    settings = TranscriptSettings.from_environment("tiktok")
    provider = environment_settings(TikTokTracks, "TIKTOK_TRANSCRIPT_")
    return make_transcript_factory(provider, settings, logging.getLogger("scraper.tiktok"))
