"""Label trend batches with an OpenAI model through the Responses API.

Standard-library only. Reads `prompt.md`, `texts.jsonl` and a batch plan from a set directory,
skips batches that already have a complete checkpoint in any of the given directories, sends the
rest to the model with a strict JSON schema (closed label enum), retries omitted or invalid items,
and writes one checkpoint per batch in the same format as the earlier annotation runs:

    {"batch_id": 0, "mode": "candidate", "model": "...", "count": 50, "retried_items": 0,
     "warnings": [], "items": [...], "usage": {...}}

The API key is read from `OPENAI_API_KEY`, or from `--env-file` when unset.

Example (Batch API, half price):
    python3 label_openai.py check-model sets/trend-labels-20261127 --env-file ../../deploy/.env
    python3 label_openai.py submit sets/trend-labels-20261127 --env-file ../../deploy/.env --limit 1
    python3 label_openai.py collect sets/trend-labels-20261127 --env-file ../../deploy/.env --wait
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from trend_taxonomy import ALL_LABELS, format_document_for_llm, reconcile_batch

logger = logging.getLogger("ground_truth.label_openai")

API_BASE = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-6-luna"
# HTTP statuses worth retrying: rate limit, request timeout, conflict and transient server errors.
RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504})


class ApiError(RuntimeError):
    """Raised when the OpenAI API returns a non-retryable error or retries are exhausted.

    Attributes:
        status: HTTP status code, or None for network-level failures.
    """

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class Usage:
    """Token usage accumulated over one or more Responses API calls.

    Attributes:
        input_tokens: Total input tokens billed.
        cached_tokens: Portion of input tokens served from the prompt cache.
        output_tokens: Total output tokens billed (includes reasoning tokens).
        reasoning_tokens: Portion of output tokens spent on reasoning.
        calls: Number of API calls made.
    """

    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    calls: int = 0

    def add_response(self, usage: Mapping[str, object] | None) -> None:
        """Add the `usage` block of one Responses API payload.

        Args:
            usage: The `usage` object of a response, or None when absent.
        """

        self.calls += 1
        if not isinstance(usage, Mapping):
            return
        self.input_tokens += _as_int(usage.get("input_tokens"))
        self.output_tokens += _as_int(usage.get("output_tokens"))
        input_details = usage.get("input_tokens_details")
        if isinstance(input_details, Mapping):
            self.cached_tokens += _as_int(input_details.get("cached_tokens"))
        output_details = usage.get("output_tokens_details")
        if isinstance(output_details, Mapping):
            self.reasoning_tokens += _as_int(output_details.get("reasoning_tokens"))

    def merge(self, other: Usage) -> None:
        """Add another usage record into this one.

        Args:
            other: Usage to add.
        """

        self.input_tokens += other.input_tokens
        self.cached_tokens += other.cached_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_tokens += other.reasoning_tokens
        self.calls += other.calls

    def to_dict(self) -> dict[str, int]:
        """Return the usage as a JSON-serializable dict."""

        return {
            "input_tokens": self.input_tokens,
            "cached_tokens": self.cached_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "calls": self.calls,
        }


@dataclass
class BatchResult:
    """Outcome of labeling one batch.

    Attributes:
        batch_id: Batch identifier from the plan.
        items: Valid predictions in plan order (complete only when `missing` is empty).
        missing: IDs still unlabeled after all retry rounds.
        retried_items: Number of item slots re-sent in retry rounds.
        warnings: Validation diagnostics collected across rounds.
        usage: Token usage of all calls for this batch.
    """

    batch_id: int
    items: list[dict[str, object]] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    retried_items: int = 0
    warnings: list[str] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)


def _as_int(value: object) -> int:
    """Return `value` as int when it is an int (not bool), else 0."""

    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def build_label_schema() -> dict[str, object]:
    """Build the strict JSON schema the model must follow.

    The `label` field is an enum of the 15 allowed labels, so the API rejects out-of-taxonomy labels
    at decode time instead of leaving them to post-validation.

    Returns:
        JSON schema dict for `{"items": [{content_item_id, label, unsure, reason}]}`.
    """

    return {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "content_item_id": {"type": "string"},
                        "label": {"type": "string", "enum": list(ALL_LABELS)},
                        "unsure": {"type": "boolean"},
                        "reason": {"type": "string"},
                    },
                    "required": ["content_item_id", "label", "unsure", "reason"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["items"],
        "additionalProperties": False,
    }


def build_user_message(docs: Sequence[Mapping[str, object]]) -> str:
    """Render the per-call user message listing the posts to label.

    Args:
        docs: Documents from `texts.jsonl`, in the order they should be labeled.

    Returns:
        Plain-text message with one numbered block per post.
    """

    blocks = [format_document_for_llm(doc, index=position) for position, doc in enumerate(docs, start=1)]
    header = (
        f"Label each of the {len(docs)} posts below. Return exactly one item per content_item_id, "
        "copying the id verbatim.\n\n"
    )
    return header + "\n\n---\n\n".join(blocks)


def build_request_body(
    model: str,
    instructions: str,
    docs: Sequence[Mapping[str, object]],
    reasoning_effort: str | None,
) -> dict[str, object]:
    """Build the JSON body of one `POST /v1/responses` call.

    Args:
        model: Model identifier.
        instructions: Static labeling prompt (`prompt.md`), identical across calls so it can be cached.
        docs: Documents to label in this call.
        reasoning_effort: Reasoning effort to request, or None to use the model default.

    Returns:
        Request body dict.
    """

    body: dict[str, object] = {
        "model": model,
        "instructions": instructions,
        "input": build_user_message(docs),
        "store": False,
        "text": {
            "format": {
                "type": "json_schema",
                "name": "trend_labels",
                "strict": True,
                "schema": build_label_schema(),
            }
        },
    }
    if reasoning_effort:
        body["reasoning"] = {"effort": reasoning_effort}
    return body


def extract_output_items(payload: Mapping[str, object]) -> list[object]:
    """Extract the labeled items from a Responses API payload.

    Args:
        payload: Parsed JSON response of `POST /v1/responses`.

    Returns:
        The raw `items` list from the model output (unvalidated).

    Raises:
        ValueError: The response is refused, incomplete, has no text output, or is not valid JSON
            with an `items` list.
    """

    status = payload.get("status")
    if status not in (None, "completed"):
        details = payload.get("incomplete_details") or payload.get("error")
        raise ValueError(f"response status {status!r}: {details}")

    texts: list[str] = []
    output = payload.get("output")
    for entry in output if isinstance(output, list) else []:
        if not isinstance(entry, Mapping) or entry.get("type") != "message":
            continue
        content = entry.get("content")
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, Mapping):
                continue
            if part.get("type") == "refusal":
                raise ValueError(f"model refused: {part.get('refusal')}")
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                texts.append(str(part["text"]))
    if not texts:
        raise ValueError("response has no output_text")

    try:
        parsed = json.loads("".join(texts))
    except json.JSONDecodeError as exc:
        raise ValueError(f"output is not valid JSON: {exc}") from exc
    items = parsed.get("items") if isinstance(parsed, Mapping) else None
    if not isinstance(items, list):
        raise ValueError("output JSON has no items list")
    return items


def find_completed_batch_ids(plan_batches: Sequence[Mapping[str, object]], done_dirs: Sequence[Path]) -> set[int]:
    """Find plan batches that already have a checkpoint covering every planned ID.

    A checkpoint counts only if its items include all `content_item_ids` of the planned batch, so a
    partial or stale file is labeled again.

    Args:
        plan_batches: `batches` list of the batch plan.
        done_dirs: Directories holding `batch_XXXX.json` checkpoints (missing dirs are ignored).

    Returns:
        Set of completed batch IDs.
    """

    completed: set[int] = set()
    for batch in plan_batches:
        batch_id = int(str(batch["batch_id"]))
        expected = {str(item_id) for item_id in batch["content_item_ids"]}  # type: ignore[union-attr]
        for directory in done_dirs:
            path = directory / f"batch_{batch_id:04d}.json"
            if not path.exists():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                logger.warning("unreadable checkpoint path=%s error=%s", path, exc)
                continue
            items = payload.get("items") if isinstance(payload, Mapping) else None
            labeled = {str(item.get("content_item_id")) for item in items or [] if isinstance(item, Mapping)}
            if expected <= labeled:
                completed.add(batch_id)
                break
    return completed


class ResponsesClient:
    """Minimal OpenAI Responses API client with retry and exponential backoff.

    Args:
        api_key: OpenAI API key.
        api_base: API base URL.
        timeout: Per-request timeout in seconds.
        max_attempts: Attempts per request for retryable failures.
    """

    def __init__(self, api_key: str, api_base: str = API_BASE, timeout: float = 300.0, max_attempts: int = 6) -> None:
        self._api_key = api_key
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._max_attempts = max_attempts

    def _request(self, method: str, path: str, body: Mapping[str, object] | None = None) -> dict[str, object]:
        """Send one JSON HTTP request, retrying transient failures.

        Args:
            method: HTTP method.
            path: Path relative to the API base, e.g. `/responses`.
            body: JSON body, or None.

        Returns:
            Parsed JSON response.

        Raises:
            ApiError: Non-retryable HTTP error, or retries exhausted.
        """

        data = json.dumps(body).encode("utf-8") if body is not None else None
        raw = self._request_raw(method, path, data, "application/json")
        return json.loads(raw.decode("utf-8"))

    def _request_raw(self, method: str, path: str, data: bytes | None, content_type: str) -> bytes:
        """Send one HTTP request with a raw body and return the raw response body.

        Args:
            method: HTTP method.
            path: Path relative to the API base.
            data: Request body bytes, or None.
            content_type: Value of the `Content-Type` header.

        Returns:
            Response body bytes.

        Raises:
            ApiError: Non-retryable HTTP error, or retries exhausted.
        """

        last_error: ApiError | None = None
        for attempt in range(1, self._max_attempts + 1):
            request = urllib.request.Request(
                f"{self._api_base}{path}",
                data=data,
                method=method,
                headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": content_type},
            )
            try:
                with urllib.request.urlopen(request, timeout=self._timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:500]
                last_error = ApiError(f"HTTP {exc.code} on {method} {path}: {detail}", status=exc.code)
                if exc.code not in RETRYABLE_STATUSES:
                    raise last_error from exc
                retry_after = exc.headers.get("retry-after") if exc.headers else None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
                last_error = ApiError(f"network error on {method} {path}: {exc}")
                retry_after = None
            if attempt == self._max_attempts:
                break
            delay = _backoff_seconds(attempt, retry_after)
            logger.warning("retrying request path=%s attempt=%d delay=%.1fs error=%s", path, attempt, delay, last_error)
            time.sleep(delay)
        raise ApiError(f"retries exhausted: {last_error}", status=last_error.status if last_error else None)

    def get_model(self, model: str) -> dict[str, object]:
        """Fetch model metadata (`GET /v1/models/{model}`) to confirm the model exists for this key.

        Args:
            model: Model identifier.

        Returns:
            Model metadata.
        """

        return self._request("GET", f"/models/{model}")

    def create_response(self, body: Mapping[str, object]) -> dict[str, object]:
        """Create one response (`POST /v1/responses`).

        Args:
            body: Request body from `build_request_body`.

        Returns:
            Parsed response payload.
        """

        return self._request("POST", "/responses", body)

    def upload_batch_file(self, filename: str, content: bytes) -> dict[str, object]:
        """Upload a JSONL request file for the Batch API (`POST /v1/files`, purpose `batch`).

        Args:
            filename: File name reported to the API.
            content: JSONL bytes, one request per line.

        Returns:
            File object (contains `id`).
        """

        data, content_type = encode_multipart({"purpose": "batch"}, "file", filename, content)
        raw = self._request_raw("POST", "/files", data, content_type)
        return json.loads(raw.decode("utf-8"))

    def create_batch(self, input_file_id: str, metadata: Mapping[str, str] | None = None) -> dict[str, object]:
        """Create a Batch API job over `/v1/responses` with a 24h completion window.

        Args:
            input_file_id: ID of the uploaded JSONL file.
            metadata: Optional string metadata attached to the job.

        Returns:
            Batch object (contains `id`, `status`).
        """

        body: dict[str, object] = {"input_file_id": input_file_id, "endpoint": "/v1/responses", "completion_window": "24h"}
        if metadata:
            body["metadata"] = dict(metadata)
        return self._request("POST", "/batches", body)

    def get_batch(self, batch_job_id: str) -> dict[str, object]:
        """Fetch a Batch API job (`GET /v1/batches/{id}`).

        Args:
            batch_job_id: Batch job ID.

        Returns:
            Batch object.
        """

        return self._request("GET", f"/batches/{batch_job_id}")

    def get_file_content(self, file_id: str) -> str:
        """Download a file's content (`GET /v1/files/{id}/content`).

        Args:
            file_id: File ID (e.g. a batch output or error file).

        Returns:
            File content as text.
        """

        return self._request_raw("GET", f"/files/{file_id}/content", None, "application/json").decode("utf-8")


def encode_multipart(fields: Mapping[str, str], file_field: str, filename: str, content: bytes) -> tuple[bytes, str]:
    """Encode a multipart/form-data body with text fields and one file.

    Args:
        fields: Plain text form fields.
        file_field: Form field name of the file.
        filename: File name of the file part.
        content: File bytes.

    Returns:
        Tuple `(body_bytes, content_type_header)`.
    """

    boundary = f"----groundtruth{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for name, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
        )
    parts.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            "Content-Type: application/jsonl\r\n\r\n"
        ).encode("utf-8")
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _backoff_seconds(attempt: int, retry_after: str | None) -> float:
    """Compute the wait before the next attempt, honoring a numeric `Retry-After` header.

    Args:
        attempt: 1-based attempt number that just failed.
        retry_after: Value of the `Retry-After` header, if any.

    Returns:
        Seconds to sleep (capped at 60).
    """

    if retry_after:
        try:
            return min(60.0, max(1.0, float(retry_after)))
        except ValueError:
            logger.debug("non-numeric retry-after header value=%r", retry_after)
    # Jitter spreads retries of concurrent workers so they do not hit the rate limit together.
    return min(60.0, 2.0**attempt) + random.uniform(0.0, 1.0)


def edit_distance(left: str, right: str, limit: int) -> int:
    """Compute the Levenshtein distance between two strings, stopping early past `limit`.

    Args:
        left: First string.
        right: Second string.
        limit: Distances above this value are reported as `limit + 1`.

    Returns:
        Edit distance, or `limit + 1` when it exceeds `limit`.
    """

    if abs(len(left) - len(right)) > limit:
        return limit + 1
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, start=1):
        current = [i]
        for j, right_char in enumerate(right, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (left_char != right_char)))
        if min(current) > limit:
            return limit + 1
        previous = current
    return min(previous[-1], limit + 1)


def repair_near_miss_ids(
    expected_ids: Sequence[str],
    raw_items: Sequence[object],
    max_distance: int = 3,
) -> tuple[list[object], list[str]]:
    """Map mistyped `content_item_id`s back to the planned ID they were meant to copy.

    The model occasionally copies a UUID with one or two wrong characters. An unknown ID is
    rewritten only when exactly one expected ID that the output does not already contain lies
    within `max_distance` edits, and no other unknown ID claims that same expected ID; every
    other case is left untouched so it stays missing.

    Args:
        expected_ids: Planned IDs sent in the call.
        raw_items: Raw output items (not mutated).
        max_distance: Largest edit distance accepted as a typo.

    Returns:
        Tuple `(items, warnings)`: items with repaired IDs (copies where changed) and one warning
        per repair.
    """

    expected_set = set(expected_ids)
    returned = {
        str(item.get("content_item_id")) for item in raw_items if isinstance(item, Mapping)
    }
    unreturned = [item_id for item_id in expected_ids if item_id not in returned]
    proposals: dict[int, str] = {}
    for index, item in enumerate(raw_items):
        if not isinstance(item, Mapping):
            continue
        item_id = item.get("content_item_id")
        if not isinstance(item_id, str) or item_id in expected_set:
            continue
        candidates = [cand for cand in unreturned if edit_distance(item_id, cand, max_distance) <= max_distance]
        if len(candidates) == 1:
            proposals[index] = candidates[0]

    claimed: dict[str, int] = {}
    for target in proposals.values():
        claimed[target] = claimed.get(target, 0) + 1
    items = list(raw_items)
    warnings: list[str] = []
    for index, target in proposals.items():
        if claimed[target] != 1:
            continue
        original = items[index]
        assert isinstance(original, Mapping)
        warnings.append(f"repaired content_item_id {original.get('content_item_id')} -> {target}")
        items[index] = {**original, "content_item_id": target}
    return items, warnings


def label_batch(
    client: ResponsesClient,
    model: str,
    instructions: str,
    batch_id: int,
    expected_ids: Sequence[str],
    texts_by_id: Mapping[str, Mapping[str, object]],
    reasoning_effort: str | None,
    retry_rounds: int = 3,
) -> BatchResult:
    """Label one batch, re-sending only omitted or invalid items in later rounds.

    Args:
        client: API client.
        model: Model identifier.
        instructions: Static labeling prompt.
        batch_id: Batch identifier, for logs and output.
        expected_ids: Planned `content_item_id`s of the batch, in order.
        texts_by_id: Documents keyed by `content_item_id`.
        reasoning_effort: Reasoning effort, or None.
        retry_rounds: Extra rounds for items still missing after the first call.

    Returns:
        BatchResult; `missing` is non-empty when some items could not be labeled.

    Raises:
        ApiError: The API failed with a non-retryable error or retries were exhausted.
    """

    result = BatchResult(batch_id=batch_id)
    valid: dict[str, dict[str, object]] = {}
    pending = list(expected_ids)
    for round_index in range(retry_rounds + 1):
        if not pending:
            break
        if round_index > 0:
            result.retried_items += len(pending)
            logger.info("retrying items batch_id=%d round=%d count=%d", batch_id, round_index, len(pending))
        body = build_request_body(model, instructions, [texts_by_id[item_id] for item_id in pending], reasoning_effort)
        payload = client.create_response(body)
        result.usage.add_response(payload.get("usage"))  # type: ignore[arg-type]
        try:
            raw_items = extract_output_items(payload)
        except ValueError as exc:
            result.warnings.append(f"round {round_index}: {exc}")
            logger.warning("unusable response batch_id=%d round=%d error=%s", batch_id, round_index, exc)
            continue
        raw_items, repair_warnings = repair_near_miss_ids(pending, raw_items)
        round_valid, pending, round_warnings = reconcile_batch(pending, raw_items)
        round_warnings = repair_warnings + round_warnings
        valid.update(round_valid)
        result.warnings.extend(f"round {round_index}: {warning}" for warning in round_warnings)

    result.items = [valid[item_id] for item_id in expected_ids if item_id in valid]
    result.missing = [item_id for item_id in expected_ids if item_id not in valid]
    return result


def write_checkpoint(out_dir: Path, result: BatchResult, model: str) -> Path:
    """Write a completed batch checkpoint atomically.

    Args:
        out_dir: Output directory.
        result: Completed batch result (no missing items).
        model: Model identifier recorded in the checkpoint.

    Returns:
        Path of the written file.
    """

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"batch_{result.batch_id:04d}.json"
    payload = {
        "batch_id": result.batch_id,
        "mode": "candidate",
        "model": model,
        "count": len(result.items),
        "retried_items": result.retried_items,
        "warnings": result.warnings,
        "items": result.items,
        "usage": result.usage.to_dict(),
    }
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(path)
    return path


@dataclass(frozen=True)
class Prices:
    """Per-million-token prices in USD used to estimate spend from reported usage.

    Attributes:
        input: Price of uncached input tokens.
        cached_input: Price of cached input tokens.
        output: Price of output tokens (reasoning included).
    """

    input: float
    cached_input: float
    output: float


# Batch API list prices for gpt-6-luna as published by third-party trackers on 2026-11-28
# (half the synchronous rates). Override with --price-* once confirmed on OpenAI's pricing page.
DEFAULT_BATCH_PRICES = Prices(input=0.05, cached_input=0.005, output=0.25)
DEFAULT_SYNC_PRICES = Prices(input=0.10, cached_input=0.01, output=0.50)
# Batch job states after which no more output will be produced.
TERMINAL_BATCH_STATES = frozenset({"completed", "failed", "expired", "cancelled"})


def estimate_cost(usage: Usage, prices: Prices) -> float:
    """Estimate USD spend of `usage` at `prices`.

    Args:
        usage: Accumulated token usage.
        prices: Per-million-token prices.

    Returns:
        Estimated cost in USD.
    """

    uncached = max(0, usage.input_tokens - usage.cached_tokens)
    return (
        uncached * prices.input + usage.cached_tokens * prices.cached_input + usage.output_tokens * prices.output
    ) / 1_000_000


def custom_id_for(batch_id: int) -> str:
    """Return the Batch API `custom_id` used for a plan batch."""

    return f"batch_{batch_id:04d}"


def batch_id_from_custom_id(custom_id: str) -> int:
    """Parse a plan batch ID back from a `custom_id`.

    Args:
        custom_id: Value produced by `custom_id_for`.

    Returns:
        Plan batch ID.

    Raises:
        ValueError: The value does not follow the `batch_XXXX` pattern.
    """

    prefix, _, number = custom_id.partition("_")
    if prefix != "batch" or not number.isdigit():
        raise ValueError(f"unexpected custom_id: {custom_id!r}")
    return int(number)


def build_batch_jsonl(
    plan_batches: Sequence[Mapping[str, object]],
    texts_by_id: Mapping[str, Mapping[str, object]],
    model: str,
    instructions: str,
    reasoning_effort: str | None,
) -> bytes:
    """Build the Batch API input file: one `/v1/responses` request per plan batch.

    Args:
        plan_batches: Plan batches to submit.
        texts_by_id: Documents keyed by `content_item_id`.
        model: Model identifier.
        instructions: Static labeling prompt.
        reasoning_effort: Reasoning effort, or None.

    Returns:
        JSONL bytes.
    """

    lines: list[str] = []
    for batch in plan_batches:
        ids = [str(item_id) for item_id in batch["content_item_ids"]]  # type: ignore[union-attr]
        body = build_request_body(model, instructions, [texts_by_id[item_id] for item_id in ids], reasoning_effort)
        request = {
            "custom_id": custom_id_for(int(str(batch["batch_id"]))),
            "method": "POST",
            "url": "/v1/responses",
            "body": body,
        }
        lines.append(json.dumps(request, ensure_ascii=False))
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_batch_output(
    output_text: str,
    plan_by_id: Mapping[int, Sequence[str]],
) -> tuple[list[BatchResult], list[tuple[int, str]]]:
    """Turn a Batch API output file into per-batch results.

    Args:
        output_text: Content of the job's output (or error) file, JSONL.
        plan_by_id: Planned `content_item_id`s keyed by plan batch ID.

    Returns:
        Tuple `(results, failures)`:
        - `results`: One BatchResult per successful request line (may still have `missing` items).
        - `failures`: `(batch_id, reason)` for lines with an HTTP error or unusable body.
    """

    results: list[BatchResult] = []
    failures: list[tuple[int, str]] = []
    for line in output_text.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        batch_id = batch_id_from_custom_id(str(record.get("custom_id")))
        expected_ids = list(plan_by_id.get(batch_id, []))
        response = record.get("response") if isinstance(record.get("response"), Mapping) else None
        error = record.get("error")
        if response is None or response.get("status_code") != 200:
            status = response.get("status_code") if response else None
            failures.append((batch_id, f"status={status} error={error or (response or {}).get('body')}"))
            continue
        body = response.get("body") if isinstance(response.get("body"), Mapping) else {}
        result = BatchResult(batch_id=batch_id)
        result.usage.add_response(body.get("usage"))  # type: ignore[union-attr]
        try:
            raw_items = extract_output_items(body)  # type: ignore[arg-type]
        except ValueError as exc:
            failures.append((batch_id, str(exc)))
            results.append(result)
            continue
        raw_items, repair_warnings = repair_near_miss_ids(expected_ids, raw_items)
        valid, missing, warnings = reconcile_batch(expected_ids, raw_items)
        warnings = repair_warnings + warnings
        result.items = [valid[item_id] for item_id in expected_ids if item_id in valid]
        result.missing = missing
        result.warnings = warnings
        results.append(result)
    return results, failures


def load_jobs(state_path: Path) -> list[dict[str, object]]:
    """Load the local Batch API job registry.

    Args:
        state_path: Path of the JSON registry file.

    Returns:
        List of job records (empty when the file does not exist).
    """

    if not state_path.exists():
        return []
    return json.loads(state_path.read_text(encoding="utf-8"))


def save_jobs(state_path: Path, jobs: Sequence[Mapping[str, object]]) -> None:
    """Persist the local Batch API job registry atomically.

    Args:
        state_path: Path of the JSON registry file.
        jobs: Job records.
    """

    tmp_path = state_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(list(jobs), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(state_path)


def pending_batch_ids(jobs: Sequence[Mapping[str, object]]) -> set[int]:
    """Collect plan batch IDs held by jobs that are not yet collected or failed.

    Args:
        jobs: Job records.

    Returns:
        Batch IDs that must not be submitted again yet.
    """

    held: set[int] = set()
    for job in jobs:
        if job.get("collected") or job.get("status") in {"failed", "cancelled", "expired"}:
            continue
        held.update(int(batch_id) for batch_id in job.get("batch_ids", []))  # type: ignore[union-attr]
    return held


def load_env_key(env_file: Path, name: str) -> str:
    """Read one variable from a dotenv file without exporting the others.

    Supports `NAME=value`, `export NAME=value` and single or double quotes. The value is never logged.

    Args:
        env_file: Path of the dotenv file.
        name: Variable name.

    Returns:
        The value, or an empty string when absent.
    """

    for line in env_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].lstrip()
        key, sep, value = stripped.partition("=")
        if sep and key.strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
                value = value[1:-1]
            return value
    return ""


def read_jsonl(path: Path) -> list[dict[str, object]]:
    """Read a JSON Lines file, skipping blank lines.

    Args:
        path: File path.

    Returns:
        List of parsed rows.
    """

    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


@dataclass
class Context:
    """Shared CLI state built from arguments.

    Attributes:
        args: Parsed arguments.
        work_dir: `<set_dir>/.work`.
        out_dir: Checkpoint directory for this model.
        state_path: Batch job registry path.
        client: API client.
    """

    args: argparse.Namespace
    work_dir: Path
    out_dir: Path
    state_path: Path
    client: ResponsesClient


def select_batches(ctx: Context, exclude: set[int]) -> list[dict[str, object]]:
    """Pick plan batches that still need labels, honoring --batch-ids and --limit.

    Args:
        ctx: CLI context.
        exclude: Extra batch IDs to skip (e.g. held by pending jobs).

    Returns:
        Selected plan batches.
    """

    args = ctx.args
    plan = json.loads((ctx.work_dir / args.plan).read_text(encoding="utf-8"))
    plan_batches: list[dict[str, object]] = plan["batches"]
    done_dirs = [ctx.out_dir, *(ctx.work_dir / name for name in args.done_dirs)]
    completed = find_completed_batch_ids(plan_batches, done_dirs)
    selected = [b for b in plan_batches if int(str(b["batch_id"])) not in completed | exclude]
    if args.batch_ids:
        wanted = set(args.batch_ids)
        selected = [b for b in selected if int(str(b["batch_id"])) in wanted]
    if args.limit is not None:
        selected = selected[: args.limit]
    logger.info(
        "plan loaded total_batches=%d completed=%d held_by_jobs=%d selected=%d selected_docs=%d",
        len(plan_batches),
        len(completed),
        len(exclude),
        len(selected),
        sum(len(b["content_item_ids"]) for b in selected),  # type: ignore[arg-type]
    )
    return selected


def cmd_submit(ctx: Context) -> int:
    """Submit not-yet-labeled batches as one Batch API job and record it locally."""

    jobs = load_jobs(ctx.state_path)
    selected = select_batches(ctx, pending_batch_ids(jobs))
    if not selected or ctx.args.dry_run:
        return 0
    instructions = (ctx.args.set_dir / "prompt.md").read_text(encoding="utf-8")
    texts_by_id = {str(row["content_item_id"]): row for row in read_jsonl(ctx.args.set_dir / "texts.jsonl")}
    content = build_batch_jsonl(selected, texts_by_id, ctx.args.model, instructions, ctx.args.reasoning_effort)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    filename = f"trend-labels-{stamp}.jsonl"
    (ctx.work_dir / "openai_inputs").mkdir(exist_ok=True)
    (ctx.work_dir / "openai_inputs" / filename).write_bytes(content)

    file_obj = ctx.client.upload_batch_file(filename, content)
    job = ctx.client.create_batch(str(file_obj["id"]), metadata={"set": ctx.args.set_dir.name, "model": ctx.args.model})
    batch_ids = [int(str(b["batch_id"])) for b in selected]
    jobs.append(
        {
            "job_id": job["id"],
            "input_file_id": file_obj["id"],
            "input_file": filename,
            "model": ctx.args.model,
            "batch_ids": batch_ids,
            "submitted_at": stamp,
            "status": job.get("status"),
            "collected": False,
        }
    )
    save_jobs(ctx.state_path, jobs)
    logger.info(
        "batch job submitted job_id=%s requests=%d bytes=%d status=%s",
        job["id"],
        len(batch_ids),
        len(content),
        job.get("status"),
    )
    return 0


def refresh_jobs(ctx: Context, jobs: list[dict[str, object]]) -> None:
    """Refresh status of uncollected jobs in place and log their progress."""

    for job in jobs:
        if job.get("collected"):
            continue
        remote = ctx.client.get_batch(str(job["job_id"]))
        job["status"] = remote.get("status")
        job["output_file_id"] = remote.get("output_file_id")
        job["error_file_id"] = remote.get("error_file_id")
        counts = remote.get("request_counts") or {}
        job["request_counts"] = counts
        logger.info(
            "batch job status job_id=%s status=%s completed=%s failed=%s total=%s",
            job["job_id"],
            job["status"],
            counts.get("completed"),  # type: ignore[union-attr]
            counts.get("failed"),  # type: ignore[union-attr]
            counts.get("total"),  # type: ignore[union-attr]
        )


def collect_job(ctx: Context, job: dict[str, object], plan_by_id: Mapping[int, Sequence[str]], prices: Prices) -> Usage:
    """Download a terminal job's outputs, write complete checkpoints and report spend.

    Batches that failed or came back incomplete are left without a checkpoint, so the next
    `submit` picks them up again.

    Args:
        ctx: CLI context.
        job: Job record (mutated: marked collected, summary stored).
        plan_by_id: Planned IDs keyed by plan batch ID.
        prices: Prices for the spend estimate.

    Returns:
        Token usage of the job.
    """

    usage = Usage()
    written: list[int] = []
    incomplete: list[int] = []
    failures: list[tuple[int, str]] = []
    for key in ("output_file_id", "error_file_id"):
        file_id = job.get(key)
        if not file_id:
            continue
        results, file_failures = parse_batch_output(ctx.client.get_file_content(str(file_id)), plan_by_id)
        failures.extend(file_failures)
        for result in results:
            usage.merge(result.usage)
            if result.items and not result.missing:
                write_checkpoint(ctx.out_dir, result, str(job["model"]))
                written.append(result.batch_id)
            elif result.items:
                incomplete.append(result.batch_id)
    for batch_id, reason in failures[:10]:
        logger.warning("batch request failed job_id=%s batch_id=%d reason=%s", job["job_id"], batch_id, reason[:300])
    job["collected"] = True
    job["summary"] = {
        "written": len(written),
        "incomplete": sorted(incomplete),
        "failed": sorted({batch_id for batch_id, _ in failures}),
        "usage": usage.to_dict(),
        "estimated_cost_usd": round(estimate_cost(usage, prices), 4),
    }
    logger.info(
        "batch job collected job_id=%s written=%d incomplete=%d failed=%d usage=%s estimated_cost_usd=%.4f",
        job["job_id"],
        len(written),
        len(incomplete),
        len(job["summary"]["failed"]),  # type: ignore[index]
        json.dumps(usage.to_dict()),
        estimate_cost(usage, prices),
    )
    return usage


def cmd_collect(ctx: Context) -> int:
    """Refresh jobs, optionally wait until they finish, then collect every terminal job."""

    args = ctx.args
    prices = Prices(args.price_input, args.price_cached, args.price_output)
    jobs = load_jobs(ctx.state_path)
    plan = json.loads((ctx.work_dir / args.plan).read_text(encoding="utf-8"))
    plan_by_id = {int(str(b["batch_id"])): [str(i) for i in b["content_item_ids"]] for b in plan["batches"]}
    while True:
        refresh_jobs(ctx, jobs)
        save_jobs(ctx.state_path, jobs)
        open_jobs = [job for job in jobs if not job.get("collected") and job.get("status") not in TERMINAL_BATCH_STATES]
        if not args.wait or not open_jobs:
            break
        time.sleep(args.poll_seconds)

    total = Usage()
    for job in jobs:
        if job.get("collected") or job.get("status") not in TERMINAL_BATCH_STATES:
            continue
        total.merge(collect_job(ctx, job, plan_by_id, prices))
        save_jobs(ctx.state_path, jobs)
    spent = sum(float(job.get("summary", {}).get("estimated_cost_usd", 0.0)) for job in jobs)  # type: ignore[union-attr]
    logger.info("spend so far (all collected jobs) estimated_cost_usd=%.4f this_run_usd=%.4f", spent, estimate_cost(total, prices))
    return 0


def cmd_sync(ctx: Context) -> int:
    """Label batches with synchronous calls (full price); for small reruns only."""

    args = ctx.args
    selected = select_batches(ctx, pending_batch_ids(load_jobs(ctx.state_path)))
    if args.dry_run or not selected:
        return 0
    instructions = (args.set_dir / "prompt.md").read_text(encoding="utf-8")
    texts_by_id = {str(row["content_item_id"]): row for row in read_jsonl(args.set_dir / "texts.jsonl")}
    totals = Usage()
    totals_lock = threading.Lock()
    failed: list[int] = []

    def run(batch: Mapping[str, object]) -> BatchResult:
        """Label one planned batch (worker body)."""

        ids = [str(item_id) for item_id in batch["content_item_ids"]]  # type: ignore[union-attr]
        return label_batch(ctx.client, args.model, instructions, int(str(batch["batch_id"])), ids, texts_by_id, args.reasoning_effort)

    with ThreadPoolExecutor(max_workers=max(1, args.concurrency)) as pool:
        futures = {pool.submit(run, batch): int(str(batch["batch_id"])) for batch in selected}
        for future in as_completed(futures):
            batch_id = futures[future]
            try:
                result = future.result()
            except ApiError as exc:
                failed.append(batch_id)
                logger.error("batch failed batch_id=%d error=%s", batch_id, exc)
                continue
            with totals_lock:
                totals.merge(result.usage)
            if result.missing:
                failed.append(batch_id)
                logger.error("batch incomplete batch_id=%d missing=%d", batch_id, len(result.missing))
                continue
            write_checkpoint(ctx.out_dir, result, args.model)
            logger.info("batch labeled batch_id=%d items=%d usage=%s", batch_id, len(result.items), json.dumps(result.usage.to_dict()))
    logger.info(
        "sync run finished failed=%d usage=%s estimated_cost_usd=%.4f",
        len(failed),
        json.dumps(totals.to_dict()),
        estimate_cost(totals, DEFAULT_SYNC_PRICES),
    )
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint.

    Subcommands: `check-model`, `submit` (Batch API, half price), `collect` (status, download,
    checkpoints, spend; `--wait` polls until done), `sync` (full price, small reruns).

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Exit code: 0 on success, 1 when some batches failed, 2 on setup errors.
    """

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("check-model", "submit", "collect", "sync"))
    parser.add_argument("set_dir", type=Path, help="Set directory, e.g. sets/trend-labels-20261127")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model identifier (default {DEFAULT_MODEL}).")
    parser.add_argument("--env-file", type=Path, default=None, help="Dotenv file to read OPENAI_API_KEY from when unset.")
    parser.add_argument("--plan", default="batches_plan.json", help="Batch plan file name inside .work/.")
    parser.add_argument("--out-dir", default="batches_luna", help="Checkpoint directory name inside .work/.")
    parser.add_argument("--done-dirs", nargs="*", default=["batches_codex"], help="Checkpoint dirs inside .work/ to skip.")
    parser.add_argument("--state-file", default="openai_jobs.json", help="Batch job registry file name inside .work/.")
    parser.add_argument("--batch-ids", type=int, nargs="*", default=None, help="Only these batch IDs.")
    parser.add_argument("--limit", type=int, default=None, help="Submit or label at most this many batches.")
    parser.add_argument("--reasoning-effort", default=None, help="Reasoning effort (e.g. minimal, low); default: model default.")
    parser.add_argument("--dry-run", action="store_true", help="Only report which batches would be sent.")
    parser.add_argument("--wait", action="store_true", help="collect: poll until every job reaches a terminal state.")
    parser.add_argument("--poll-seconds", type=int, default=60, help="collect --wait: seconds between polls.")
    parser.add_argument("--concurrency", type=int, default=8, help="sync: parallel API calls.")
    parser.add_argument("--price-input", type=float, default=DEFAULT_BATCH_PRICES.input, help="USD per 1M uncached input tokens.")
    parser.add_argument("--price-cached", type=float, default=DEFAULT_BATCH_PRICES.cached_input, help="USD per 1M cached input tokens.")
    parser.add_argument("--price-output", type=float, default=DEFAULT_BATCH_PRICES.output, help="USD per 1M output tokens.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    work_dir: Path = args.set_dir / ".work"
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key and args.env_file is not None:
        api_key = load_env_key(args.env_file, "OPENAI_API_KEY")
    if not api_key and not args.dry_run:
        logger.error("OPENAI_API_KEY is not set (pass --env-file or export it)")
        return 2
    ctx = Context(args, work_dir, work_dir / args.out_dir, work_dir / args.state_file, ResponsesClient(api_key))

    if args.command == "check-model":
        try:
            info = ctx.client.get_model(args.model)
        except ApiError as exc:
            logger.error("model check failed model=%s error=%s", args.model, exc)
            return 2
        logger.info("model available id=%s owned_by=%s", info.get("id"), info.get("owned_by"))
        return 0
    try:
        if args.command == "submit":
            return cmd_submit(ctx)
        if args.command == "collect":
            return cmd_collect(ctx)
        return cmd_sync(ctx)
    except ApiError as exc:
        logger.error("api call failed command=%s error=%s", args.command, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
