"""Shared taxonomy, regex pre-screening rules, prompt builder, and validation logic for trend labeling.

Pure standard-library module used by `export_corpus.py`, `qa_trend_labels.py`, and the batch
annotation runner. Never reads clustering or trend outputs.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

TREND_LABELS: tuple[str, ...] = (
    "organ_donation",
    "iphone_duo",
    "bigbang",
    "california_fitness",
    "halloween",
    "olympia",
    "a2_prison_escape",
    "us_midterms",
    "laos_na_visit",
    "shark_binh_trial",
    "quan_nha_haha",
    "ecco",
    "binance_hack",
    "france_unrest",
)
NOISE_LABEL = "noise"
ALL_LABELS: tuple[str, ...] = (*TREND_LABELS, NOISE_LABEL)
ALLOWED_LABEL_SET: frozenset[str] = frozenset(ALL_LABELS)

# Backtest window from `trend-labels-brief.md` section 3 (7 days before first run + bt-66k-v07r8).
BACKTEST_WINDOW_START = datetime(2026, 10, 13, 17, 0, 0, tzinfo=timezone.utc)
BACKTEST_WINDOW_END = datetime(2026, 11, 4, 5, 0, 0, tzinfo=timezone.utc)
VN_TZ = timezone(timedelta(hours=7))

# Truncation limits given in `trend-labels-brief.md` section 3.
RAW_TEXT_CHAR_LIMIT = 2000
TRANSCRIPT_CHAR_LIMIT = 1500
TITLE_CHAR_LIMIT = 500
TAGS_MAX_ITEMS = 40

# Case-insensitive cross-check regexes from `trend-labels-brief.md` section 4 step 2.
REGEX_RULES: dict[str, str] = {
    "organ_donation": r"hiến (mô|tạng)|hiến mô, tạng|ghép tạng",
    "iphone_duo": r"iphone duo",
    "bigbang": r"big ?bang|g-?dragon|taeyang|daesung",
    "california_fitness": r"california fitness|cali fitness|california centuryon|\bcfyc\b|california (gym|yoga)",
    "halloween": r"halloween",
    "olympia": r"olympia|đường lên đỉnh",
    "a2_prison_escape": r"trại giam a2|trốn trại",
    "us_midterms": r"bầu cử giữa (kỳ|nhiệm kỳ)|midterm",
    "laos_na_visit": r"quốc hội lào",
    "shark_binh_trial": r"shark bình|mr\.? ?pips",
    "quan_nha_haha": r"nhà haha",
    "ecco": r"\becco\b",
    "binance_hack": r"binance",
    "france_unrest": (
        r"(biểu tình|bạo loạn|đình công).{0,60}(pháp|paris)"
        r"|(pháp|paris).{0,60}(biểu tình|bạo loạn|đình công)"
    ),
}

PROMPT_VERSION = "trend-labels-v1"


def compile_regex_rules(rules: Mapping[str, str] | None = None) -> dict[str, re.Pattern[str]]:
    """Compile trend pre-screen regex patterns with case-insensitive matching.

    Args:
        rules: Mapping from trend label to regex pattern string; defaults to `REGEX_RULES`.

    Returns:
        Compiled pattern dictionary keyed by trend label.
    """

    source = REGEX_RULES if rules is None else rules
    return {label: re.compile(pattern, re.IGNORECASE | re.DOTALL) for label, pattern in source.items()}


def document_search_blob(doc: Mapping[str, object]) -> str:
    """Concatenate all text-bearing fields of a document for regex cross-checking.

    Args:
        doc: Exported document record from `texts.jsonl`.

    Returns:
        Single string joining title, raw text, transcript, tags, and v3 analysis_text.
    """

    parts: list[str] = []
    for key in ("title", "text", "transcript", "analysis_text"):
        value = doc.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    tags = doc.get("tags")
    if isinstance(tags, Sequence) and not isinstance(tags, (str, bytes)):
        tag_text = " ".join(str(tag) for tag in tags if tag)
        if tag_text:
            parts.append(tag_text)
    return "\n".join(parts)


def match_regex_rules(
    doc: Mapping[str, object],
    compiled_rules: Mapping[str, re.Pattern[str]],
) -> list[str]:
    """Return every trend label whose cross-check regex matches the document.

    Args:
        doc: Exported document record.
        compiled_rules: Output of `compile_regex_rules`.

    Returns:
        Ordered list of matching trend labels (empty when no rule matches).
    """

    blob = document_search_blob(doc)
    if not blob:
        return []
    return [label for label, pattern in compiled_rules.items() if pattern.search(blob) is not None]


def parse_iso_utc(value: str | datetime | None) -> datetime | None:
    """Parse an ISO-8601 timestamp or datetime into a timezone-aware UTC datetime.

    Args:
        value: RFC 3339 / ISO-8601 string, datetime object, or None.

    Returns:
        UTC-aware datetime, or None when input is None or empty.
    """

    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def format_iso_utc(value: datetime | None) -> str | None:
    """Format a datetime as RFC 3339 UTC (`YYYY-MM-DDTHH:MM:SSZ`), or None.

    Args:
        value: Datetime object or None.

    Returns:
        UTC string ending with `Z`, or None.
    """

    if value is None:
        return None
    utc = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return utc.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def vn_date_string(published_at: str | datetime | None) -> str | None:
    """Return the `YYYY-MM-DD` calendar date in UTC+7 (Vietnam time), or None.

    Args:
        published_at: UTC timestamp string, datetime, or None.

    Returns:
        Vietnam-time date string or None.
    """

    parsed = parse_iso_utc(published_at)
    if parsed is None:
        return None
    return parsed.astimezone(VN_TZ).strftime("%Y-%m-%d")


def is_in_backtest_window(published_at: str | datetime | None) -> bool:
    """Return True when `published_at` lies inside the backtest window (inclusive).

    Args:
        published_at: UTC timestamp string, datetime, or None.

    Returns:
        Whether the timestamp is inside `[BACKTEST_WINDOW_START, BACKTEST_WINDOW_END]`.
    """

    parsed = parse_iso_utc(published_at)
    if parsed is None:
        return False
    return BACKTEST_WINDOW_START <= parsed <= BACKTEST_WINDOW_END


def _clean_clip(text: object, limit: int) -> str:
    """Normalize excessive blank lines/whitespace and truncate to `limit` characters."""

    if not isinstance(text, str):
        return ""
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


def format_document_for_llm(doc: Mapping[str, object], index: int | None = None) -> str:
    """Render one document for LLM labeling using only the fields allowed by section 3.

    Includes source, channel, publication date (Vietnam time + UTC; falls back to collected_at note
    when `published_at` is null), title, first 2,000 chars of raw text, first 1,500 chars of
    successful transcript, and tags. Never exposes topics, clusters, queries, or flags.

    Args:
        doc: Exported document dict from `texts.jsonl`.
        index: Optional 1-based position inside the batch.

    Returns:
        Compact plain-text block representing the document.
    """

    prefix = f"[{index}] " if index is not None else ""
    item_id = str(doc["content_item_id"])
    source = str(doc.get("source") or "unknown")
    channel = str(doc.get("channel") or "unknown")
    published = parse_iso_utc(doc.get("published_at") if isinstance(doc.get("published_at"), (str, datetime)) else None)
    if published is not None:
        date_display = published.astimezone(VN_TZ).strftime("%Y-%m-%d %H:%M VN")
    else:
        collected = parse_iso_utc(doc.get("collected_at") if isinstance(doc.get("collected_at"), (str, datetime)) else None)
        if collected is not None:
            date_display = f"unknown (collected {collected.astimezone(VN_TZ).strftime('%Y-%m-%d VN')})"
        else:
            date_display = "unknown"

    lines = [
        f"{prefix}content_item_id: {item_id}",
        f"source: {source} | channel: {channel} | date: {date_display}",
    ]

    title = _clean_clip(doc.get("title"), TITLE_CHAR_LIMIT)
    raw_text = _clean_clip(doc.get("text"), RAW_TEXT_CHAR_LIMIT)
    transcript = _clean_clip(doc.get("transcript"), TRANSCRIPT_CHAR_LIMIT)
    raw_tags = doc.get("tags")
    tags: list[str] = []
    if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes)):
        tags = [str(tag).strip() for tag in raw_tags if str(tag).strip()][:TAGS_MAX_ITEMS]

    if title:
        lines.append(f"title: {title}")
    if raw_text:
        lines.append(f"text: {raw_text}")
    if transcript:
        lines.append(f"transcript: {transcript}")
    if tags:
        lines.append("tags: " + ", ".join(tags))
    if not (title or raw_text or transcript or tags):
        fallback = _clean_clip(doc.get("analysis_text"), RAW_TEXT_CHAR_LIMIT)
        if fallback:
            lines.append(f"text: {fallback}")
        else:
            lines.append("text: <empty>")

    return "\n".join(lines)


def extract_section_2_verbatim(brief_text: str) -> str:
    """Extract section 2 (label table and edge-case rules) verbatim from `trend-labels-brief.md`.

    Args:
        brief_text: Full Markdown contents of `trend-labels-brief.md`.

    Returns:
        Exact Markdown text of section 2, stripped of trailing blank lines.

    Raises:
        ValueError: Section 2 or section 3 heading is missing.
    """

    start_marker = "## 2. "
    end_marker = "\n## 3. "
    start = brief_text.find(start_marker)
    if start == -1:
        raise ValueError("brief is missing section 2 heading")
    end = brief_text.find(end_marker, start)
    if end == -1:
        raise ValueError("brief is missing section 3 heading after section 2")
    return brief_text[start:end].strip()


def build_prompt_markdown(brief_path: Path) -> str:
    """Construct the exact static system/task prompt written to `prompt.md`.

    Contains section 2 of the brief verbatim, followed by the closed label list and strict JSON
    output instructions. Never includes section 6 expectation thresholds.

    Args:
        brief_path: Path to `trend-labels-brief.md`.

    Returns:
        Prompt Markdown string.
    """

    section_2 = extract_section_2_verbatim(brief_path.read_text(encoding="utf-8"))
    allowed_csv = ", ".join(f"`{label}`" for label in ALL_LABELS)
    return (
        "# Trend Labeling Instructions\n\n"
        "You are an independent ground-truth annotator classifying Vietnamese social media and news posts "
        "into a closed taxonomy of 14 trend events plus `noise`.\n"
        "Read every post carefully (source, channel, publication date, title, text, transcript, and tags) "
        "and apply the taxonomy and edge-case rules below verbatim.\n\n"
        f"{section_2}\n\n"
        "## Output Requirements\n\n"
        f"- Closed label list (15 values ONLY): {allowed_csv}.\n"
        "- Assign **exactly one** label to **every** `content_item_id` provided in the batch. Do not omit, "
        "merge, duplicate, or alter any `content_item_id`.\n"
        "- Set `unsure: true` ONLY when the content is genuinely ambiguous after applying all 9 rules above; "
        "do not overuse `unsure`.\n"
        "- Write `reason` as one concise sentence (Vietnamese or English) justifying the chosen label.\n"
        "- Return strictly valid JSON matching the required schema: "
        '`{"items": [{"content_item_id": "...", "label": "...", "unsure": false, "reason": "..."}]}`.\n'
        "- Do not inspect external files, databases, or system outputs; decide strictly from the post text provided.\n"
    )


def validate_label_item(raw: object) -> tuple[dict[str, object] | None, str | None]:
    """Validate and normalize one raw LLM prediction record.

    Args:
        raw: Candidate dict parsed from LLM JSON output.

    Returns:
        Tuple `(normalized_record, error_message)`. When valid, `error_message` is None.
    """

    if not isinstance(raw, Mapping):
        return None, "item is not an object"
    item_id = raw.get("content_item_id")
    if not isinstance(item_id, str) or not item_id.strip():
        return None, "missing or empty content_item_id"
    label = raw.get("label")
    if not isinstance(label, str) or label.strip() not in ALLOWED_LABEL_SET:
        return None, f"invalid label: {label!r}"
    unsure = raw.get("unsure")
    if not isinstance(unsure, bool):
        return None, f"unsure must be bool, got {type(unsure).__name__}"
    reason = raw.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return None, "missing or empty reason"
    cleaned_reason = " ".join(reason.split())
    return {
        "content_item_id": item_id.strip(),
        "label": label.strip(),
        "unsure": unsure,
        "reason": cleaned_reason,
    }, None


def reconcile_batch(
    expected_ids: Sequence[str],
    raw_items: Iterable[object],
) -> tuple[dict[str, dict[str, object]], list[str], list[str]]:
    """Validate LLM outputs for one batch and identify missing or invalid IDs for retry.

    Args:
        expected_ids: Exact ordered `content_item_id`s sent in the batch.
        raw_items: Raw item dicts returned by the LLM.

    Returns:
        Tuple `(valid_by_id, missing_or_failed_ids, warnings)`:
        - `valid_by_id`: Valid normalized predictions keyed by `content_item_id`.
        - `missing_or_failed_ids`: Expected IDs that were omitted, duplicated inconsistently, or invalid.
        - `warnings`: Diagnostic strings for logging.
    """

    expected_set = set(expected_ids)
    valid: dict[str, dict[str, object]] = {}
    conflicting: set[str] = set()
    warnings: list[str] = []

    for index, raw in enumerate(raw_items):
        normalized, error = validate_label_item(raw)
        if error is not None or normalized is None:
            warnings.append(f"row {index}: {error}")
            continue
        item_id = str(normalized["content_item_id"])
        if item_id not in expected_set:
            warnings.append(f"unknown content_item_id: {item_id}")
            continue
        if item_id in valid:
            if valid[item_id]["label"] != normalized["label"] or valid[item_id]["unsure"] != normalized["unsure"]:
                conflicting.add(item_id)
                warnings.append(f"conflicting duplicate for {item_id}")
            continue
        valid[item_id] = normalized

    for item_id in conflicting:
        valid.pop(item_id, None)

    missing_or_failed = [item_id for item_id in expected_ids if item_id not in valid]
    return valid, missing_or_failed, warnings


def sorted_ids_sha256(content_item_ids: Iterable[str]) -> str:
    """Compute the SHA-256 hex digest of sorted `content_item_id`s joined by newlines.

    Args:
        content_item_ids: Iterable of `content_item_id` strings.

    Returns:
        Lowercase hexadecimal SHA-256 digest.
    """

    payload = "\n".join(sorted(content_item_ids)).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()
