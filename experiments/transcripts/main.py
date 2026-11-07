"""Probe existing TikTok/YouTube subtitles without downloading audio or video."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
from html import unescape
from html.parser import HTMLParser
import json
import logging
from pathlib import Path
import random
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree

LOGGER = logging.getLogger("transcript_experiment")
MAX_PAGE_BYTES = 5 * 1024 * 1024
MAX_CAPTION_BYTES = 2 * 1024 * 1024


class ProbeError(Exception):
    """Carry a safe outcome code and optional HTTP status without exposing signed request URLs."""

    def __init__(self, code: str, http_status: int | None = None):
        """Initialize the public failure code/status; accept no response bodies or credentials."""
        super().__init__(code)
        self.code = code
        self.http_status = http_status


class ScriptReader(HTMLParser):
    """Collect only the requested JSON script from HTML without executing page JavaScript."""

    def __init__(self, script_id: str):
        """Initialize target script identity and captured fragments; return None."""
        super().__init__(convert_charrefs=False)
        self.script_id = script_id
        self.active = False
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Start capturing when a script tag has the configured ID."""
        if tag == "script":
            self.active = dict(attrs).get("id") == self.script_id

    def handle_endtag(self, tag: str) -> None:
        """Stop capturing at the end of a script element."""
        if tag == "script":
            self.active = False

    def handle_data(self, data: str) -> None:
        """Append the requested script body without recording other page data."""
        if self.active:
            self.parts.append(data)


def fetch_text(url: str, timeout: float = 15, limit: int = MAX_PAGE_BYTES,
               expected_format: str | None = None, post_body: dict | None = None) -> tuple[str, int, int]:
    """Fetch bounded text; allow mislabeled advertised WebVTT only after a 64-byte signature check, otherwise reject media."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ProbeError("invalid_resource_url")
    if re.search(r"\.(?:mp4|m4a|mp3|webm|m3u8|m4s|ts)(?:$|[?])", parsed.path, re.IGNORECASE):
        raise ProbeError("media_resource_rejected")
    headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.7"}
    if post_body is not None:
        headers["Content-Type"] = "application/json"
    request = Request(url, data=json.dumps(post_body).encode() if post_body is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            prefix = b""
            if not (content_type.startswith("text/") or content_type in {"application/json", "application/xml", "application/ttml+xml", "application/x-subrip"}):
                if expected_format != "webvtt":
                    raise ProbeError("non_text_resource_rejected", response.status)
                # Some TikTok subtitle endpoints advertise video/mp4 for actual WebVTT.
                prefix = response.read(64)
                if not prefix.lstrip(b"\xef\xbb\xbf \n\r\t").startswith(b"WEBVTT"):
                    raise ProbeError("non_text_resource_rejected", response.status)
            content = prefix + response.read(max(0, limit + 1 - len(prefix)))
            if len(content) > limit:
                raise ProbeError("resource_too_large", response.status)
            return content.decode("utf-8-sig"), response.status, len(content)
    except HTTPError as error:
        raise ProbeError("access_denied" if error.code in (403, 429) else "http_error", error.code) from None
    except (URLError, TimeoutError, OSError):
        raise ProbeError("network_error") from None
    except UnicodeDecodeError:
        raise ProbeError("invalid_text_encoding") from None


def youtube_tracks(page: str, video_id: str, player_data: dict | None = None) -> tuple[list[dict], dict]:
    """Extract public player caption tracks for the expected video; return observations or raise a safe access/parse error."""
    if player_data is None:
        match = re.search(r'(?:var\s+)?ytInitialPlayerResponse\s*=\s*', page)
        if not match:
            raise ProbeError("metadata_unavailable")
        try:
            data, _ = json.JSONDecoder().raw_decode(page[match.end():])
        except json.JSONDecodeError:
            raise ProbeError("metadata_parse_error") from None
    else:
        data = player_data
    actual_id = data.get("videoDetails", {}).get("videoId")
    if actual_id is not None and actual_id != video_id:
        raise ProbeError("video_id_mismatch")
    playability = data.get("playabilityStatus", {})
    status = playability.get("status")
    if status != "OK":
        reason = str(playability.get("reason", "")).casefold()
        if "not a bot" in reason:
            raise ProbeError("challenge")
        raise ProbeError("login_required" if status == "LOGIN_REQUIRED" else "video_unavailable")
    tracks = data.get("captions", {}).get("playerCaptionsTracklistRenderer", {}).get("captionTracks", [])
    return [{"url": track["baseUrl"], "language": track.get("languageCode"), "format": None,
             "is_generated": track.get("kind") == "asr", "provenance": "youtube_player_caption_tracks"}
            for track in tracks if isinstance(track, dict) and isinstance(track.get("baseUrl"), str)], {"metadata_observed": True, "playability": status}


def youtube_caption_metadata(page: str, video_id: str, timeout: float) -> tuple[list[dict], dict]:
    """Request caption metadata through the public player interface used by youtube-transcript-api; never fetch media formats."""
    match = re.search(r'"INNERTUBE_API_KEY":\s*"([a-zA-Z0-9_-]+)"', page)
    if not match:
        raise ProbeError("metadata_unavailable")
    payload, status, size = fetch_text(
        "https://www.youtube.com/youtubei/v1/player?key=" + match.group(1), timeout,
        post_body={"context": {"client": {"clientName": "ANDROID", "clientVersion": "20.10.38"}}, "videoId": video_id},
    )
    try:
        data = json.loads(payload)
        tracks, evidence = youtube_tracks("", video_id, player_data=data)
    except (json.JSONDecodeError, AttributeError, TypeError):
        raise ProbeError("metadata_parse_error") from None
    for track in tracks:
        track["provenance"] = "youtube_player_android_caption_tracks"
    evidence.update(metadata_surface="youtube_player_android", metadata_http_status=status, metadata_bytes=size)
    return tracks, evidence


def tiktok_tracks(page: str, video_id: str) -> tuple[list[dict], dict]:
    """Read subtitleInfos from public video detail metadata; distinguish access/metadata failures from absent tracks."""
    reader = ScriptReader("__UNIVERSAL_DATA_FOR_REHYDRATION__")
    reader.feed(page)
    reader.close()
    if not reader.parts:
        if re.search(r'<script[^>]+id=["\x27]cs["\x27]', page) or "please wait" in page.casefold():
            raise ProbeError("challenge")
        raise ProbeError("metadata_unavailable")
    try:
        scope = json.loads("".join(reader.parts)).get("__DEFAULT_SCOPE__", {})
    except json.JSONDecodeError:
        raise ProbeError("metadata_parse_error") from None
    detail = scope.get("webapp.video-detail")
    if not isinstance(detail, dict):
        raise ProbeError("metadata_unavailable")
    item = detail.get("itemInfo", {}).get("itemStruct")
    if not isinstance(item, dict) or not item:
        raise ProbeError("video_unavailable" if detail.get("statusCode") else "metadata_unavailable")
    if str(item.get("id")) != video_id:
        raise ProbeError("video_id_mismatch")
    video = item.get("video", {})
    subtitles = video.get("subtitleInfos", [])
    if not isinstance(subtitles, list):
        raise ProbeError("metadata_parse_error")
    tracks = [{"url": track["Url"], "language": track.get("LanguageCodeName"),
               "format": track.get("Format"), "is_generated": None, "provenance": "tiktok_web_subtitle_infos"}
              for track in subtitles if isinstance(track, dict) and isinstance(track.get("Url"), str)]
    return tracks, {"metadata_observed": True, "detail_status": detail.get("statusCode"),
                    "subtitle_infos_present": "subtitleInfos" in video, "duration_seconds": video.get("duration")}


def clean_caption(text: str) -> str:
    """Return decoded caption text with markup/spacing removed; preserve words, numbers, punctuation, and Vietnamese."""
    return " ".join(unescape(re.sub(r"<[^>]*>", "", text)).split())


def parse_subtitles(payload: str) -> list[dict]:
    """Parse public JSON3/utterances, XML, or VTT/SRT captions into timed text; reject malformed or empty payloads."""
    stripped = payload.lstrip()
    if not stripped:
        raise ProbeError("empty_subtitles")
    segments: list[dict] = []
    try:
        if stripped.startswith("{"):
            data = json.loads(payload)
            if "events" in data:
                for event in data["events"]:
                    text = clean_caption("".join(segment.get("utf8", "") for segment in event.get("segs", [])))
                    if text:
                        segments.append({"text": text, "start": event.get("tStartMs", 0) / 1000,
                                         "duration": event["dDurationMs"] / 1000 if "dDurationMs" in event else None})
            elif "utterances" in data:
                for utterance in data["utterances"]:
                    text = clean_caption(utterance.get("text", ""))
                    if text:
                        start, end = utterance.get("start_time"), utterance.get("end_time")
                        segments.append({"text": text, "start": start / 1000 if start is not None else None,
                                         "duration": (end - start) / 1000 if start is not None and end is not None else None})
            else:
                raise ProbeError("subtitle_parse_error")
        elif stripped.startswith("<"):
            root = ElementTree.fromstring(payload)
            if root.tag.rsplit("}", 1)[-1] not in ("transcript", "timedtext"):
                raise ProbeError("subtitle_parse_error")
            for element in root.iter():
                if element.tag.rsplit("}", 1)[-1] not in ("text", "p"):
                    continue
                text = clean_caption("".join(element.itertext()))
                if text:
                    start, duration = element.get("start"), element.get("dur")
                    segments.append({"text": text, "start": float(start) if start is not None else float(element.get("t", 0)) / 1000,
                                     "duration": float(duration) if duration is not None else float(element.get("d")) / 1000 if element.get("d") else None})
        else:
            for block in re.split(r"\r?\n\s*\r?\n", payload):
                lines = block.splitlines()
                timing = next((index for index, line in enumerate(lines) if "-->" in line), None)
                if timing is None:
                    continue
                text = clean_caption(" ".join(lines[timing + 1:]))
                if text:
                    bounds = lines[timing].split("-->")
                    start, end = parse_timestamp(bounds[0].strip()), parse_timestamp(bounds[1].strip().split()[0])
                    segments.append({"text": text, "start": start, "duration": end - start})
    except (json.JSONDecodeError, ElementTree.ParseError, TypeError, ValueError, KeyError, AttributeError):
        raise ProbeError("subtitle_parse_error") from None
    if not segments:
        raise ProbeError("empty_subtitles")
    return segments


def parse_timestamp(value: str) -> float:
    """Convert a VTT/SRT MM:SS or HH:MM:SS timestamp to seconds; raise ValueError for invalid fields."""
    parts = value.replace(",", ".").split(":")
    if len(parts) not in (2, 3):
        raise ValueError("Invalid caption timestamp")
    result = 0.0
    for part in parts:
        result = result * 60 + float(part)
    return result


def select_sample(path: Path, per_source: int = 10, seed: int = 42) -> list[dict]:
    """Return unique video inputs balanced between seed/search observations where possible; raise on malformed input/invalid limits."""
    if per_source < 1:
        raise ValueError("per_source must be positive")
    grouped: dict[str, dict[str, dict]] = defaultdict(dict)
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = json.loads(line)
            source = record.get("source")
            if source not in ("tiktok", "youtube"):
                continue
            video_id = str(record["external_id"])
            if source == "tiktok":
                valid = re.fullmatch(r"https://www\.tiktok\.com/@[\w.-]+/video/" + re.escape(video_id) + r"/?", record["url"])
            else:
                valid = re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id)
            if not valid:
                raise ValueError("Invalid input video identity")
            previous = grouped[source].get(video_id)
            if previous is None or record["collected_at"] > previous["collected_at"]:
                grouped[source][video_id] = record
    selected = []
    for source in ("tiktok", "youtube"):
        rows = list(grouped[source].values())
        random.Random(f"{seed}:{source}").shuffle(rows)
        chosen = []
        for scope in ("seed", "expanded"):
            chosen.extend([row for row in rows if row["discovery"]["scope"] == scope][:per_source // 2])
        chosen_ids = {row["external_id"] for row in chosen}
        chosen.extend(row for row in rows if row["external_id"] not in chosen_ids)
        for row in chosen[:per_source]:
            content = row["content"]
            selected.append({"source": source, "external_id": row["external_id"],
                             "url": row["url"] if source == "tiktok" else f'https://www.youtube.com/watch?v={row["external_id"]}',
                             "title": content.get("title"), "caption": content.get("text"), "discovery": row["discovery"],
                             "published_at": row.get("published_at")})
    return selected


def language_matches(observed: str | None, requested: str) -> bool:
    """Match observed ISO-639 two/three-letter Vietnamese/English codes across platform locale variants."""
    aliases = {"vie": "vi", "eng": "en"}
    left = str(observed).replace("_", "-").split("-")[0].casefold()
    right = requested.replace("_", "-").split("-")[0].casefold()
    return aliases.get(left, left) == aliases.get(right, right)


def probe_video(record: dict, timeout: float = 15, language: str = "vi") -> dict:
    """Probe one page and at most one matching subtitle track; return safe evidence and text without storing page/track URLs."""
    result = {**record, "status": "metadata_unavailable", "evidence": {}, "text": None, "segments": []}
    try:
        page, status, size = fetch_text(record["url"], timeout)
        result["evidence"].update(page_http_status=status, page_bytes=size)
        if record["source"] == "tiktok":
            tracks, evidence = tiktok_tracks(page, str(record["external_id"]))
        else:
            tracks, evidence = youtube_caption_metadata(page, str(record["external_id"]), timeout)
        result["evidence"].update(evidence, track_count=len(tracks),
                                  available_languages=sorted({str(track["language"]) for track in tracks}))
        if not tracks:
            result["status"] = "no_tracks_observed"
            return result
        matches = [track for track in tracks if language_matches(track["language"], language)]
        if not matches:
            result["status"] = "language_unavailable"
            return result
        track = sorted(matches, key=lambda item: (item["is_generated"] is True, item.get("format") != "webvtt"))[0]
        result.update(language=track["language"], is_generated=track["is_generated"], provenance=track["provenance"])
        payload, status, size = fetch_text(track["url"], timeout, MAX_CAPTION_BYTES, expected_format=track.get("format"))
        result["evidence"].update(caption_http_status=status, caption_bytes=size)
        segments = parse_subtitles(payload)
        text = "\n".join(segment["text"] for index, segment in enumerate(segments)
                         if index == 0 or segment["text"] != segments[index - 1]["text"])
        result.update(status="success", text=text, segments=segments)
    except ProbeError as error:
        result["status"] = error.code
        if error.http_status is not None:
            result["evidence"]["failure_http_status"] = error.http_status
    return result


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write UTF-8 JSONL records; propagate filesystem and invalid-number errors."""
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def run(args: argparse.Namespace) -> dict:
    """Run a bounded sample, persist each outcome, and stop a source on explicit blocks or three inconclusive failures."""
    records = [record for record in select_sample(args.input, args.per_source, args.seed) if record["source"] in args.sources]
    args.output.mkdir(parents=True, exist_ok=False)
    write_jsonl(args.output / "inputs.jsonl", records)
    results, stopped, inconclusive = [], {}, Counter()
    started = time.monotonic()
    with (args.output / "results.jsonl").open("w", encoding="utf-8") as stream:
        for record in records:
            source = record["source"]
            if source in stopped:
                result = {**record, "status": "not_attempted", "reason": stopped[source], "text": None, "segments": [], "evidence": {}}
            else:
                result = probe_video(record, args.timeout, args.language)
                if result["status"] in ("access_denied", "challenge", "login_required"):
                    stopped[source] = result["status"]
                if result["status"] in ("metadata_unavailable", "network_error", "metadata_parse_error"):
                    inconclusive[source] += 1
                    if inconclusive[source] >= 3:
                        stopped[source] = "consecutive_inconclusive_results"
                else:
                    inconclusive[source] = 0
                time.sleep(args.delay)
            results.append(result)
            stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n")
            stream.flush()
            LOGGER.info(json.dumps({"event": "video_probed", "source": source, "video_id": record["external_id"],
                                    "status": result["status"], "characters": len(result.get("text") or "")}, ensure_ascii=False))
    summary = {"created_at": datetime.now(timezone.utc).isoformat(), "input": str(args.input),
               "input_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(), "seed": args.seed,
               "per_source": args.per_source, "language": args.language, "transport": "public_http_metadata_v3",
               "downloads": "HTML and subtitle text only; no audio/video", "by_source": {},
               "elapsed_seconds": round(time.monotonic() - started, 2)}
    for source in args.sources:
        rows = [row for row in results if row["source"] == source]
        summary["by_source"][source] = {"selected": len(rows), "attempted": sum(row["status"] != "not_attempted" for row in rows),
                                        "outcomes": dict(Counter(row["status"] for row in rows)),
                                        "text_characters": sum(len(row.get("text") or "") for row in rows)}
    (args.output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    """Parse bounded experiment options and print saved summary; exit on invalid configuration or IO errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-source", type=int, default=10)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--language", default="vi")
    parser.add_argument("--sources", nargs="+", choices=("tiktok", "youtube"), default=("tiktok", "youtube"))
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--delay", type=float, default=3)
    args = parser.parse_args()
    if args.timeout <= 0 or args.delay < 0:
        parser.error("Timeout must be positive and delay must be nonnegative")
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    print(json.dumps(run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
