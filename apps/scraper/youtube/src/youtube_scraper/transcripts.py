"""Find existing caption tracks through public YouTube player metadata."""

import json
import logging
import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlencode, urlsplit

from scraper_shared.transcripts.enrichment import (
    TranscriptEnricher,
    make_transcript_factory,
)
from scraper_shared.transcripts.http import validate_url
from scraper_shared.transcripts.models import (
    TextClient,
    Track,
    TranscriptError,
    TranscriptSettings,
)
from scraper_shared.transcripts.settings import environment_settings


@dataclass(frozen=True, slots=True)
class YouTubeTracks:
    """Keep unofficial caption discovery separate from the official Data API client."""

    client_name: str = "ANDROID"
    client_version: str = "20.10.38"
    watch_url: str = "https://www.youtube.com/watch"
    player_url: str = "https://www.youtube.com/youtubei/v1/player"

    def __post_init__(self) -> None:
        """Reject invalid client identifiers and endpoint syntax without exposing values."""

        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", self.client_name):
            raise ValueError("CLIENT_NAME must be a client identifier")
        if not re.fullmatch(r"[A-Za-z0-9._-]+", self.client_version):
            raise ValueError("CLIENT_VERSION must be a client version")
        for name in ("watch_url", "player_url"):
            try:
                url = urlsplit(getattr(self, name))
                valid = (url.scheme == "https" and url.hostname and not url.username and not url.password
                         and url.port in (None, 443) and not url.query and not url.fragment)
            except ValueError:
                valid = False
            if not valid:
                raise ValueError(name.upper() + " must be a credential-free HTTPS endpoint without query")

    def tracks(self, event: dict, metadata: dict, client: TextClient, deadline: float) -> list[Track]:
        """Read one exact player's caption metadata; access/parse failures raise TranscriptError."""

        identity = event["external_id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", identity):
            raise TranscriptError("INVALID_VIDEO_ID")
        page = client.fetch(self.watch_url + "?" + urlencode({"v": identity}), deadline)
        match = re.search(r'"INNERTUBE_API_KEY":\s*"([a-zA-Z0-9_-]+)"', page)
        if not match:
            raise TranscriptError("METADATA_UNAVAILABLE")
        payload = client.fetch(
            self.player_url + "?" + urlencode({"key": match.group(1)}), deadline,
            post_body={"context": {"client": {"clientName": self.client_name, "clientVersion": self.client_version}},
                       "videoId": identity},
        )
        try:
            return player_tracks(json.loads(payload), identity, client_name=self.client_name)
        except (ValueError, TypeError, AttributeError, KeyError):
            raise TranscriptError("METADATA_PARSE_ERROR") from None


def player_tracks(data: dict, identity: str, *, client_name: str = "ANDROID") -> list[Track]:
    """Validate exact video/playability and return advertised caption tracks or a safe error."""

    if data.get("videoDetails", {}).get("videoId") != identity:
        if data.get("videoDetails", {}).get("videoId") is not None:
            raise TranscriptError("VIDEO_ID_MISMATCH")
    status = data.get("playabilityStatus", {})
    if status.get("status") != "OK":
        reason = str(status.get("reason", "")).casefold()
        if any(marker in reason for marker in ("not a bot", "không phải là rô-bốt", "không phải rô-bốt")):
            raise TranscriptError("CHALLENGE")
        if "video is private" in reason or "video riêng tư" in reason:
            raise TranscriptError("VIDEO_PRIVATE")
        # Player playability describes this video, not authentication of the whole source.
        raise TranscriptError("VIDEO_LOGIN_REQUIRED" if status.get("status") == "LOGIN_REQUIRED" else "VIDEO_UNAVAILABLE")
    if data.get("videoDetails", {}).get("videoId") != identity:
        raise TranscriptError("METADATA_UNAVAILABLE")
    tracks = data.get("captions", {}).get("playerCaptionsTracklistRenderer", {}).get("captionTracks", [])
    if not isinstance(tracks, list):
        raise TranscriptError("METADATA_PARSE_ERROR")
    result = []
    for track in tracks:
        if not isinstance(track, dict) or not isinstance(track.get("baseUrl"), str) or not isinstance(track.get("languageCode"), str):
            raise TranscriptError("METADATA_PARSE_ERROR")
        # The player identifies ASR explicitly; a missing/unknown kind is not proof of manual origin.
        generated = True if track.get("kind") == "asr" else False if track.get("vssId", "").startswith(".") else None
        result.append(Track(track["baseUrl"], track["languageCode"], generated,
                            f"youtube_player_{client_name.lower()}_caption_tracks"))
    return result


def transcript_factory_from_environment() -> Callable[[], TranscriptEnricher]:
    """Validate environment at startup and return an independent enricher factory for polls."""

    settings = TranscriptSettings.from_environment("youtube")
    provider = environment_settings(YouTubeTracks, "YOUTUBE_TRANSCRIPT_")
    for name in ("watch_url", "player_url"):
        try:
            validate_url(getattr(provider, name), settings.allowed_domains)
        except TranscriptError:
            raise ValueError("YOUTUBE_TRANSCRIPT_" + name.upper() + " is outside ALLOWED_DOMAINS") from None
    return make_transcript_factory(provider, settings, logging.getLogger("scraper.youtube"))
