"""Pluggable LLM adapters for split Decisions + Response/Writer calls (ADR-0039).

Supports independent provider selection for:
- Decisions API (`openai`, `gemini` via `gemini-decision-1`, `jev` via TypeSafe AI System One, `openai_compat` for a
  self-hosted chat server that returns logprobs)
- Response/Writer API (`openai` Responses API, `openai_compat` Chat Completions for NVIDIA NIM,
  Gemini Flash OpenAI-compatible endpoint, Groq, OpenRouter, vLLM, etc.)

All adapters expose the exact duck-typed surface expected by `cluster_judge`, `topic_writer`
and `topic_review`: `client.decisions.create(...)` and `client.responses.parse(...)`.
"""

from __future__ import annotations

import json
import logging
import math
import os
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from http.client import HTTPException
from typing import Any, TypeVar

from pydantic import BaseModel

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_common import NO, YES

logger = logging.getLogger(__name__)
T = TypeVar("T")

GEMINI_DECISIONS_DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
JEV_DECISIONS_DEFAULT_BASE_URL = "https://api.typesafe.ai/v1/systemone"

# 520-524 come from a proxy in front of the provider (Cloudflare) and pass like a 502.
_RETRYABLE_STATUS_CODES = frozenset({408, 409, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524})
# Rate limits are counted per minute, so the eight retries of a call wait about three minutes in all.
RETRY_WAIT_MAX_SECONDS = 40.0
RETRY_AFTER_MAX_SECONDS = 60.0
# Some gateways refuse the default agent of urllib.
_USER_AGENT = "llm-decisions-client/1.0"
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL | re.IGNORECASE)


class LLMProviderError(RuntimeError):
    """Raised when an external LLM Decisions or Response provider request fails."""

    def __init__(self, message: str, *, status_code: int | None = None, headers: Mapping[str, str] | None = None, transient: bool = False) -> None:
        """Wire the error.

        Args:
            message: What failed.
            status_code: HTTP status of the answer, None when there was none.
            headers: Headers of the answer, with lower-case names.
            transient: The same request may succeed later although the status does not say so.
        """

        super().__init__(message)
        self.status_code, self.headers, self.transient = status_code, headers, transient


@dataclass(frozen=True)
class TokenInputDetails:
    """Input token breakdown compatible with OpenAI usage objects."""

    cached_tokens: int = 0


@dataclass(frozen=True)
class TokenOutputDetails:
    """Output token breakdown compatible with OpenAI usage objects."""

    reasoning_tokens: int = 0


@dataclass(frozen=True)
class LLMUsage:
    """Token usage container compatible with `llm_common.sum_usage`."""

    input_tokens: int = 0
    output_tokens: int = 0
    input_tokens_details: TokenInputDetails = field(default_factory=TokenInputDetails)
    output_tokens_details: TokenOutputDetails = field(default_factory=TokenOutputDetails)


@dataclass(frozen=True)
class ChoiceProbability:
    """Single choice probability item compatible with `judgement_from`."""

    value: str
    probability: float


@dataclass(frozen=True)
class DecisionAnswer:
    """Normalized answer for one Decisions question compatible with `judgement_from`.

    Attributes:
        name: Question identifier (e.g. `kind`, `sentiment`).
        type: `choice` when answered, `refusal` otherwise.
        choice: Winning choice value, or None when refused.
        confidence: Winning confidence/probability in `[0, 1]`, or None when refused.
        probabilities: Per-choice probabilities.
    """

    name: str
    type: str
    choice: str | None = None
    confidence: float | None = None
    probabilities: tuple[ChoiceProbability, ...] = ()


@dataclass(frozen=True)
class DecisionResponse:
    """Normalized response of `client.decisions.create(...)`."""

    answers: tuple[DecisionAnswer, ...]
    usage: LLMUsage = field(default_factory=LLMUsage)


@dataclass(frozen=True)
class IncompleteDetails:
    """Incomplete reason wrapper matching OpenAI Responses `incomplete_details`."""

    reason: str


@dataclass(frozen=True)
class MessageContentItem:
    """Minimal content block matching OpenAI Responses refusal checks."""

    type: str


@dataclass(frozen=True)
class MessageOutput:
    """Minimal message wrapper matching OpenAI Responses output checks."""

    type: str
    content: tuple[MessageContentItem, ...] = ()


@dataclass(frozen=True)
class ParsedResponse:
    """Normalized response of `client.responses.parse(...)`."""

    status: str
    output_parsed: Any
    output: tuple[MessageOutput, ...] = ()
    incomplete_details: IncompleteDetails | None = None
    usage: LLMUsage = field(default_factory=LLMUsage)


def _questions_to_criteria_map(questions: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Convert internal OpenAI-shaped Decisions `questions` list to `{name: {type, instructions, criteria}}`.

    Args:
        questions: Sequence of question dicts containing `name`, `type`, `instructions`, and `choices`.

    Returns:
        Dictionary keyed by question name suitable for Gemini Decisions API and TypeSafe Jev.
    """

    mapped: dict[str, dict[str, Any]] = {}
    for question in questions:
        name = str(question["name"])
        criteria: dict[str, str] = {}
        for choice in question.get("choices", ()):
            criteria[str(choice["value"])] = str(choice.get("description", choice["value"]))
        mapped[name] = {
            "type": str(question.get("type", "choice")),
            "instructions": str(question.get("instructions", "")),
            "criteria": criteria,
        }
    return mapped


def _parse_decision_answers(
    raw_answers: Any,
    expected_names: Sequence[str],
) -> tuple[DecisionAnswer, ...]:
    """Normalize dict- or list-shaped provider decision answers into `DecisionAnswer` tuples.

    Handles both Gemini Decisions (`{"one_story": {"value": ..., "probabilities": {...}}}`) and
    Jev / OpenAI-like (`[{"name": ..., "choice": ..., "probabilities": [...]}]`) shapes.

    Args:
        raw_answers: Raw `answers` field from provider JSON response.
        expected_names: Ordered question names requested by the caller.

    Returns:
        Tuple of normalized `DecisionAnswer` entries.
    """

    by_name: dict[str, Mapping[str, Any]] = {}
    if isinstance(raw_answers, Mapping):
        for key, value in raw_answers.items():
            if isinstance(value, Mapping):
                by_name[str(key)] = value
    elif isinstance(raw_answers, Sequence) and not isinstance(raw_answers, (str, bytes)):
        for entry in raw_answers:
            if isinstance(entry, Mapping) and entry.get("name"):
                by_name[str(entry["name"])] = entry

    normalized: list[DecisionAnswer] = []
    ordered_names = list(expected_names) + [k for k in by_name if k not in expected_names]
    for name in ordered_names:
        item = by_name.get(name)
        if not item:
            normalized.append(DecisionAnswer(name=name, type="refusal"))
            continue
        if str(item.get("type", "")).lower() == "refusal" or item.get("refused") is True:
            normalized.append(DecisionAnswer(name=name, type="refusal"))
            continue

        choice_val = item.get("choice")
        if choice_val is None:
            choice_val = item.get("value")
        probs = _parse_probabilities(item.get("probabilities"))
        if choice_val is None and probs:
            choice_val = max(probs, key=lambda p: p.probability).value
        if choice_val is None:
            normalized.append(DecisionAnswer(name=name, type="refusal"))
            continue

        raw_conf = item.get("confidence")
        if raw_conf is None:
            matched = [p.probability for p in probs if p.value == str(choice_val)]
            raw_conf = matched[0] if matched else (max((p.probability for p in probs), default=1.0))
        normalized.append(
            DecisionAnswer(
                name=name,
                type="choice",
                choice=str(choice_val),
                confidence=float(raw_conf),
                probabilities=probs,
            )
        )
    return tuple(normalized)


def _parse_probabilities(raw_probs: Any) -> tuple[ChoiceProbability, ...]:
    """Parse either `{value: prob}` dict or `[{value, probability}]` list into `ChoiceProbability` items."""

    items: list[ChoiceProbability] = []
    if isinstance(raw_probs, Mapping):
        for key, val in raw_probs.items():
            try:
                items.append(ChoiceProbability(value=str(key), probability=float(val)))
            except (TypeError, ValueError):
                continue
    elif isinstance(raw_probs, Sequence) and not isinstance(raw_probs, (str, bytes)):
        for entry in raw_probs:
            if not isinstance(entry, Mapping):
                continue
            val = entry.get("value")
            prob = entry.get("probability")
            if val is None or prob is None:
                continue
            try:
                items.append(ChoiceProbability(value=str(val), probability=float(prob)))
            except (TypeError, ValueError):
                continue
    return tuple(items)


def _parse_rest_usage(payload: Mapping[str, Any]) -> LLMUsage:
    """Extract token counts from Gemini `usageMetadata` or Jev/OpenAI `usage` blocks."""

    meta = payload.get("usageMetadata") or payload.get("usage")
    if not isinstance(meta, Mapping):
        return LLMUsage()
    input_tokens = int(
        meta.get("total_input_tokens")
        or meta.get("promptTokenCount")
        or meta.get("input_tokens")
        or meta.get("prompt_tokens")
        or 0
    )
    cached_tokens = int(
        meta.get("cachedContentTokenCount")
        or (meta.get("input_tokens_details") or {}).get("cached_tokens", 0)
        or (meta.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
        or 0
    )
    output_tokens = int(
        meta.get("total_output_tokens")
        or meta.get("candidatesTokenCount")
        or meta.get("output_tokens")
        or meta.get("completion_tokens")
        or 0
    )
    reasoning_tokens = int(
        (meta.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
        or (meta.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
        or 0
    )
    return LLMUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        input_tokens_details=TokenInputDetails(cached_tokens=cached_tokens),
        output_tokens_details=TokenOutputDetails(reasoning_tokens=reasoning_tokens),
    )


@dataclass(frozen=True)
class HttpResult:
    """Minimal HTTP response returned by the stdlib transport (easily faked in tests)."""

    status_code: int
    headers: Mapping[str, str]
    body: str


HttpTransport = Callable[[str, Mapping[str, str], bytes, float], HttpResult]


def _default_http_post(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> HttpResult:
    """Issue one HTTP POST using Python stdlib `urllib.request` without external dependencies."""

    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported LLM endpoint URL scheme: {scheme!r}")
    req = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return HttpResult(resp.status, resp_headers, resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as err:
        resp_headers = {k.lower(): v for k, v in err.headers.items()} if err.headers else {}
        raw = err.read().decode("utf-8", errors="replace") if err.fp else str(err)
        return HttpResult(err.code, resp_headers, raw)


def _retry_delay_seconds(attempt: int, headers: Mapping[str, str] | None) -> float:
    """Return how long to wait before the next attempt, spread at random.

    Calls refused together would otherwise all come back together and be refused again.

    Args:
        attempt: Attempts that already failed, minus one.
        headers: Headers of the answer; a valid `retry-after` is never undercut.

    Returns:
        Seconds to wait.
    """

    spread = random.random()  # noqa: S311
    try:
        asked = float((headers or {}).get("retry-after", ""))
    except ValueError:
        asked = -1.0
    if asked >= 0:
        return max(0.5, min(asked, RETRY_AFTER_MAX_SECONDS)) * (1 + spread / 4)
    return min(1.5 * 2**attempt, RETRY_WAIT_MAX_SECONDS) * (0.5 + spread)


def _is_transient(error: Exception) -> bool:
    """Tell whether the same request may succeed later: rate limits, server errors, timeouts and lost connections."""

    from openai import APIConnectionError

    status = getattr(error, "status_code", None)
    if status is not None:
        return status in _RETRYABLE_STATUS_CODES
    return isinstance(error, (OSError, HTTPException, APIConnectionError)) or getattr(error, "transient", False)


def _with_retries(label: str, call: Callable[[], T], max_retries: int, sleep: Callable[[float], None]) -> T:
    """Call a provider again until it answers, the error is final, or the retries are used up.

    Args:
        label: Provider name for the log.
        call: One request.
        max_retries: Attempts after the first.
        sleep: Waits the given seconds.

    Returns:
        The answer of the first attempt that succeeds.

    Raises:
        Exception: The error of the last attempt.
    """

    attempt = 0
    while True:
        try:
            return call()
        except Exception as error:
            if attempt >= max_retries or not _is_transient(error):
                raise
            headers = getattr(error, "headers", None) or getattr(getattr(error, "response", None), "headers", None)
            delay = _retry_delay_seconds(attempt, headers)
            attempt += 1
            logger.warning("%s request failed (attempt %d/%d, HTTP %s, %s); retrying in %.1fs", label, attempt, max_retries + 1,
                           getattr(error, "status_code", None), type(error).__name__, delay)
        sleep(delay)


class _RestDecisionsBase:
    """Shared stdlib HTTP POST + retry loop for REST Decisions APIs (Gemini, Jev)."""

    def __init__(
        self,
        *,
        provider_label: str,
        timeout_seconds: float,
        max_retries: int = 4,
        transport: HttpTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._provider_label = provider_label
        self._timeout = timeout_seconds
        self._max_retries = max(0, max_retries)
        self._transport = transport or _default_http_post
        self._sleep = sleep

    def _post_json(self, url: str, headers: Mapping[str, str], body: Mapping[str, Any]) -> dict[str, Any]:
        """POST JSON and return the JSON object answered.

        Raises:
            LLMProviderError: The provider refused the request, or did not answer properly within the retries.
        """

        encoded = json.dumps(dict(body), ensure_ascii=False).encode("utf-8")

        def post() -> dict[str, Any]:
            """Send the request once."""

            resp = self._transport(url, headers, encoded, self._timeout)
            if resp.status_code >= 400:
                raise LLMProviderError(f"{self._provider_label} decisions HTTP {resp.status_code}: {resp.body[:400].strip()}",
                                       status_code=resp.status_code, headers=resp.headers)
            try:
                parsed = json.loads(resp.body)
            except ValueError as exc:
                raise LLMProviderError(f"{self._provider_label} decisions returned invalid JSON", transient=True) from exc
            if not isinstance(parsed, dict):
                raise LLMProviderError(f"{self._provider_label} decisions returned non-object JSON")
            return parsed

        try:
            return _with_retries(self._provider_label, post, self._max_retries, self._sleep)
        except (OSError, HTTPException) as exc:
            raise LLMProviderError(f"{self._provider_label} decisions request failed: {exc}") from exc


class GeminiDecisionsClient(_RestDecisionsBase):
    """Decisions API adapter targeting Google Gemini `gemini-decision-1` (`v1beta`)."""

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 4,
        transport: HttpTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY (or LLM_DECISION_API_KEY) is required when LLM_DECISION_PROVIDER=gemini")
        super().__init__(provider_label="gemini", timeout_seconds=timeout_seconds, max_retries=max_retries,
                         transport=transport, sleep=sleep)
        self._api_key = api_key
        self._base_url = (base_url or GEMINI_DECISIONS_DEFAULT_BASE_URL).rstrip("/")

    def create(self, *, model: str, input: str, questions: Sequence[Mapping[str, Any]]) -> DecisionResponse:
        """Evaluate choice questions with Gemini Decisions API and return calibrated probabilities.

        Args:
            model: Gemini Decisions model ID (e.g. `gemini-decision-1`).
            input: Shared evidence text.
            questions: Internal question definitions.

        Returns:
            Normalized `DecisionResponse`.
        """

        url = f"{self._base_url}/decisions"
        headers = {"Content-Type": "application/json", "x-goog-api-key": self._api_key}
        payload = {"model": model, "input": input, "questions": _questions_to_criteria_map(questions)}
        data = self._post_json(url, headers, payload)
        expected = [str(q["name"]) for q in questions]
        raw_answers = data.get("answers")
        if raw_answers is None:
            raw_answers = data.get("results") or data.get("decisions")
        return DecisionResponse(
            answers=_parse_decision_answers(raw_answers, expected),
            usage=_parse_rest_usage(data),
        )


def _jev_questions(questions: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Convert questions for Jev, which answers a yes-or-no question (`noul`) with one probability."""

    mapped = _questions_to_criteria_map(questions)
    return {name: {"type": "noul", "instructions": question["instructions"]} if set(question["criteria"]) == {YES, NO} else question
            for name, question in mapped.items()}


def _jev_answers(raw_answers: Any) -> Any:
    """Turn the single probability of every `noul` answer into the YES and NO choices the caller asked with."""

    if not isinstance(raw_answers, Mapping):
        return raw_answers
    return {name: {"probabilities": {YES: answer["noul"], NO: 1 - answer["noul"]}}
            if isinstance(answer, Mapping) and isinstance(answer.get("noul"), (int, float)) else answer for name, answer in raw_answers.items()}


class JevDecisionsClient(_RestDecisionsBase):
    """Decisions API adapter targeting TypeSafe AI Jev (`POST /v1/systemone`), also through a gateway with the same body."""

    def __init__(
        self,
        api_key: str,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
        max_retries: int = 4,
        transport: HttpTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("TYPESAFE_API_KEY (or LLM_DECISION_API_KEY) is required when LLM_DECISION_PROVIDER=jev")
        super().__init__(provider_label="jev", timeout_seconds=timeout_seconds, max_retries=max_retries,
                         transport=transport, sleep=sleep)
        self._api_key = api_key
        self._url = (base_url or JEV_DECISIONS_DEFAULT_BASE_URL).rstrip("/")

    def create(self, *, model: str, input: str, questions: Sequence[Mapping[str, Any]]) -> DecisionResponse:
        """Evaluate choice and yes-or-no questions with TypeSafe Jev System One endpoint.

        Args:
            model: Jev model ID (e.g. `jev-latest`).
            input: Shared evidence text sent as `state`.
            questions: Internal question definitions.

        Returns:
            Normalized `DecisionResponse`.
        """

        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self._api_key}", "User-Agent": _USER_AGENT}
        payload = {
            "model": model,
            "state": input,
            "questions": _jev_questions(questions),
        }
        data = self._post_json(self._url, headers, payload)
        expected = [str(q["name"]) for q in questions]
        raw_answers = data.get("answers")
        if raw_answers is None:
            raw_answers = data.get("results") or data.get("decisions")
        return DecisionResponse(
            answers=_parse_decision_answers(_jev_answers(raw_answers), expected),
            usage=_parse_rest_usage(data),
        )


class LogprobDecisionsClient:
    """Decisions adapter for OpenAI-compatible servers without that API, such as a self-hosted vLLM.

    Every question becomes one chat request answered with a single letter; the probability of each choice is read from
    the letter's logprob. The evidence comes first, so the questions about one text share the server's prefix cache.
    """

    # Below this share the model wanted to say something other than a letter, so its probabilities mean nothing.
    MIN_LETTER_MASS = 0.5

    def __init__(self, *, api_key: str, base_url: str, timeout_seconds: float = 120.0, max_retries: int = 4,
                 sdk_client: Any | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        """Wire the endpoint; tests inject `sdk_client` and `sleep`."""

        if sdk_client is None:
            if not api_key:
                raise ValueError("LLM_DECISION_API_KEY is required when LLM_DECISION_PROVIDER=openai_compat")
            from openai import OpenAI

            sdk_client = OpenAI(api_key=api_key, base_url=base_url.rstrip("/"), timeout=timeout_seconds, max_retries=0)
        self._sdk, self._max_retries, self._sleep = sdk_client, max_retries, sleep

    def create(self, *, model: str, input: str, questions: Sequence[Mapping[str, Any]]) -> DecisionResponse:
        """Answer every question about one text.

        Args:
            model: Served model ID.
            input: Evidence text.
            questions: Internal question definitions.

        Returns:
            Answers with normalized probabilities; a question whose answer was not a letter is a refusal.
        """

        answers, input_tokens, cached_tokens, output_tokens = [], 0, 0, 0
        for question in questions:
            answer, usage = self._answer(model, input, question)
            answers.append(answer)
            input_tokens += usage.input_tokens
            cached_tokens += usage.input_tokens_details.cached_tokens
            output_tokens += usage.output_tokens
        return DecisionResponse(tuple(answers), LLMUsage(input_tokens, output_tokens, TokenInputDetails(cached_tokens)))

    def _answer(self, model: str, text: str, question: Mapping[str, Any]) -> tuple[DecisionAnswer, LLMUsage]:
        """Ask one question and turn the letter probabilities into choice probabilities."""

        choices = {chr(ord("A") + index): choice for index, choice in enumerate(question["choices"])}
        options = "\n".join(f"{letter}. {choice['value']}: {choice['description']}" for letter, choice in choices.items())
        completion = _with_retries("openai_compat", lambda: self._sdk.chat.completions.create(
            model=model, temperature=0, max_tokens=1, logprobs=True, top_logprobs=20,
            messages=[{"role": "user", "content": f"{text}\n\nQuestion: {question['instructions']}\n{options}\nAnswer with one letter only."}]),
            self._max_retries, self._sleep)
        usage = _chat_usage_to_llm_usage(getattr(completion, "usage", None))
        mass = dict.fromkeys(choices, 0.0)
        logprobs = completion.choices[0].logprobs if completion.choices else None
        for entry in logprobs.content[0].top_logprobs if logprobs and logprobs.content else ():
            letter = entry.token.strip()
            if letter in mass:
                mass[letter] += math.exp(entry.logprob)
        total = sum(mass.values())
        if total < self.MIN_LETTER_MASS:
            logger.warning("decision answer is not a letter", extra={"question": question["name"], "letter_mass": round(total, 3)})
            return DecisionAnswer(name=str(question["name"]), type="refusal"), usage
        probabilities = tuple(ChoiceProbability(str(choices[letter]["value"]), value / total) for letter, value in mass.items())
        best = max(probabilities, key=lambda entry: entry.probability)
        return DecisionAnswer(str(question["name"]), "choice", best.value, best.probability, probabilities), usage


def _strict_json_schema(model_cls: type[BaseModel]) -> dict[str, Any]:
    """Build a strict JSON Schema dictionary from a Pydantic model for OpenAI-compatible `json_schema`."""

    schema = model_cls.model_json_schema()

    def _enforce(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("type") == "object" and "properties" in node:
            node["additionalProperties"] = False
            node["required"] = list(node["properties"].keys())
            for prop in node["properties"].values():
                _enforce(prop)
        for key in ("$defs", "definitions"):
            defs = node.get(key)
            if isinstance(defs, dict):
                for sub in defs.values():
                    _enforce(sub)
        if "items" in node:
            _enforce(node["items"])
        for branch in ("anyOf", "oneOf", "allOf"):
            if isinstance(node.get(branch), list):
                for item in node[branch]:
                    _enforce(item)

    _enforce(schema)
    return schema


def _clean_json_text(raw: str) -> str:
    """Strip optional reasoning `<think>...</think>` blocks and markdown code fences from model JSON."""

    cleaned = _THINK_BLOCK_RE.sub("", raw).strip()
    match = _CODE_FENCE_RE.match(cleaned)
    if match:
        cleaned = match.group(1).strip()
    # If stray commentary wraps a JSON object, isolate the outermost {...} slice.
    if cleaned and not cleaned.startswith("{"):
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return cleaned


def _chat_usage_to_llm_usage(usage: object | None) -> LLMUsage:
    """Convert an OpenAI ChatCompletion usage object to `LLMUsage`."""

    if usage is None:
        return LLMUsage()
    prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    p_details = getattr(usage, "prompt_tokens_details", None)
    c_details = getattr(usage, "completion_tokens_details", None)
    cached = int(getattr(p_details, "cached_tokens", 0) or 0) if p_details is not None else 0
    reasoning = int(getattr(c_details, "reasoning_tokens", 0) or 0) if c_details is not None else 0
    return LLMUsage(
        input_tokens=prompt_tokens,
        output_tokens=completion_tokens,
        input_tokens_details=TokenInputDetails(cached_tokens=cached),
        output_tokens_details=TokenOutputDetails(reasoning_tokens=reasoning),
    )


class OpenAICompatResponsesClient:
    """Response/Writer adapter backed by standard OpenAI-compatible `/v1/chat/completions`.

    Works with NVIDIA NIM, Google Gemini OpenAI-compatible endpoint, Groq, OpenRouter, vLLM, etc.
    Tries `response_format={"type": "json_schema", ...}` first and automatically falls back to
    `json_object` with schema instructions if a provider rejects `json_schema`.
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_seconds: float = 120.0,
        max_retries: int = 4,
        sdk_client: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if sdk_client is None and not api_key:
            raise ValueError(
                "LLM_RESPONSE_API_KEY (or NVIDIA_API_KEY / GEMINI_API_KEY / OPENAI_API_KEY) "
                "is required when LLM_RESPONSE_PROVIDER=openai_compat"
            )
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._max_retries = max_retries
        self._sleep = sleep
        self._sdk = sdk_client
        self._use_json_object = False

    def _get_sdk(self) -> Any:
        if self._sdk is None:
            from openai import OpenAI

            self._sdk = OpenAI(
                api_key=self._api_key,
                base_url=self._base_url,
                timeout=self._timeout,
                # `_with_retries` does it: the SDK gives up after some twenty seconds of waiting.
                max_retries=0,
            )
        return self._sdk

    def parse(
        self,
        *,
        model: str,
        instructions: str,
        input: str,
        text_format: type[BaseModel],
        reasoning: Mapping[str, Any] | None = None,
        max_output_tokens: int = 4000,
        store: bool = False,
    ) -> ParsedResponse:
        """Generate structured JSON matching `text_format` via Chat Completions.

        Args:
            model: Model ID on the OpenAI-compatible provider.
            instructions: System instructions.
            input: User prompt containing evidence and scored Decisions verdicts.
            text_format: Pydantic model class to parse and validate.
            reasoning: Its `effort` is sent as `reasoning_effort`. Leaving it out would let the provider choose, and DeepSeek reasons then.
            max_output_tokens: Mapped to `max_tokens`.
            store: Ignored for generic Chat Completions providers.

        Returns:
            Normalized `ParsedResponse` compatible with `_description`, `_briefing`, and `_reason`.
        """

        _ = store
        effort = (reasoning or {}).get("effort")
        options = {"reasoning_effort": effort} if effort else {}
        sdk = self._get_sdk()
        schema = _strict_json_schema(text_format)
        completion = _with_retries("openai_compat", lambda: self._create_completion(
            sdk, model, instructions, input, text_format.__name__, schema, max_output_tokens, options), self._max_retries, self._sleep)
        usage = _chat_usage_to_llm_usage(getattr(completion, "usage", None))
        choices = getattr(completion, "choices", None) or []
        finish_reason = getattr(choices[0], "finish_reason", None) if choices else None
        reasoning_tokens = usage.output_tokens_details.reasoning_tokens
        if effort == "none" and reasoning_tokens > 0:
            logger.warning(
                "openai_compat returned reasoning_tokens=%d (output_tokens=%d max_output_tokens=%d "
                "finish_reason=%s) while reasoning_effort=none for model=%s schema=%s",
                reasoning_tokens,
                usage.output_tokens,
                max_output_tokens,
                finish_reason,
                model,
                text_format.__name__,
            )
        if usage.output_tokens > max_output_tokens and finish_reason != "length":
            logger.warning(
                "openai_compat exceeded max_output_tokens without finish_reason=length: "
                "output_tokens=%d max_output_tokens=%d reasoning_tokens=%d finish_reason=%s model=%s schema=%s",
                usage.output_tokens,
                max_output_tokens,
                reasoning_tokens,
                finish_reason,
                model,
                text_format.__name__,
            )
        if not choices:
            return ParsedResponse(status="incomplete", output_parsed=None,
                                  incomplete_details=IncompleteDetails("empty_choices"), usage=usage)

        choice = choices[0]
        message = getattr(choice, "message", None)
        refusal = getattr(message, "refusal", None) if message is not None else None
        if refusal:
            return ParsedResponse(
                status="completed",
                output_parsed=None,
                output=(MessageOutput(type="message", content=(MessageContentItem(type="refusal"),)),),
                usage=usage,
            )
        if finish_reason == "length":
            return ParsedResponse(
                status="incomplete",
                output_parsed=None,
                incomplete_details=IncompleteDetails("max_output_tokens"),
                usage=usage,
            )

        content = getattr(message, "content", None) if message is not None else None
        if not isinstance(content, str) or not content.strip():
            return ParsedResponse(
                status="incomplete",
                output_parsed=None,
                incomplete_details=IncompleteDetails("empty_output"),
                usage=usage,
            )
        cleaned = _clean_json_text(content)
        try:
            parsed = text_format.model_validate_json(cleaned)
        except Exception as exc:
            logger.warning("openai_compat structured output validation failed for %s: %s", text_format.__name__, exc)
            return ParsedResponse(
                status="incomplete",
                output_parsed=None,
                incomplete_details=IncompleteDetails("invalid_json"),
                usage=usage,
            )
        return ParsedResponse(status="completed", output_parsed=parsed, usage=usage)

    def _create_completion(
        self,
        sdk: Any,
        model: str,
        instructions: str,
        user_input: str,
        schema_name: str,
        schema: dict[str, Any],
        max_tokens: int,
        options: Mapping[str, Any],
    ) -> Any:
        """Issue chat.completions.create using `json_schema` with automatic fallback to `json_object`.

        `options` are extra request fields, sent only when the caller asked for them.
        """

        if not self._use_json_object:
            try:
                return sdk.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": user_input},
                    ],
                    response_format={
                        "type": "json_schema",
                        "json_schema": {"name": schema_name, "strict": True, "schema": schema},
                    },
                    max_tokens=max_tokens,
                    **options,
                )
            except Exception as exc:
                status_code = getattr(exc, "status_code", None)
                if status_code not in (400, 422):
                    raise
                logger.info("openai_compat provider rejected json_schema (HTTP %s); falling back to json_object", status_code)
                self._use_json_object = True

        schema_instruction = (
            f"{instructions}\n\n"
            f"Trả về DUY NHẤT một đối tượng JSON hợp lệ khớp đúng schema sau (không kèm giải thích hay markdown):\n"
            f"{json.dumps(schema, ensure_ascii=False)}"
        )
        return sdk.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": schema_instruction},
                {"role": "user", "content": user_input},
            ],
            response_format={"type": "json_object"},
            max_tokens=max_tokens,
            **options,
        )


@dataclass(frozen=True)
class SplitLLMClient:
    """Composite client pairing independent Decisions and Responses adapters."""

    decisions: Any
    responses: Any


def _is_sandbase(base_url: str | None) -> bool:
    """Tell whether an endpoint belongs to the SandBase gateway, by its host name."""

    host = urllib.parse.urlsplit(base_url or "").hostname or ""
    return host == "sandbase.ai" or host.endswith(".sandbase.ai")


def _resolve_decision_api_key(provider: str, base_url: str | None, env: Mapping[str, str]) -> str:
    """Resolve the Decisions API key from explicit override or provider-specific environment variable."""

    explicit = env.get("LLM_DECISION_API_KEY", "").strip()
    if explicit:
        return explicit
    if _is_sandbase(base_url):
        # Never fall back to another vendor's key: it would be sent to the gateway.
        return env.get("SANDBASE_API_KEY", "").strip()
    if provider == "gemini":
        return env.get("GEMINI_API_KEY", "").strip()
    if provider == "jev":
        return env.get("TYPESAFE_API_KEY", "").strip()
    if provider == "openai_compat":
        # Never fall back to the OpenAI key: it would be sent to whatever server the base URL names.
        return ""
    return env.get("OPENAI_API_KEY", "").strip()


def _resolve_response_api_key(provider: str, base_url: str | None, env: Mapping[str, str]) -> str:
    """Resolve the Response/Writer API key from explicit override or provider-specific environment variable."""

    explicit = env.get("LLM_RESPONSE_API_KEY", "").strip()
    if explicit:
        return explicit
    if _is_sandbase(base_url):
        return env.get("SANDBASE_API_KEY", "").strip()
    if provider == "openai_compat" and base_url:
        lower = base_url.lower()
        if "nvidia.com" in lower and env.get("NVIDIA_API_KEY", "").strip():
            return env.get("NVIDIA_API_KEY", "").strip()
        if "googleapis.com" in lower and env.get("GEMINI_API_KEY", "").strip():
            return env.get("GEMINI_API_KEY", "").strip()
        if "groq.com" in lower and env.get("GROQ_API_KEY", "").strip():
            return env.get("GROQ_API_KEY", "").strip()
        if "openrouter.ai" in lower and env.get("OPENROUTER_API_KEY", "").strip():
            return env.get("OPENROUTER_API_KEY", "").strip()
    return env.get("OPENAI_API_KEY", "").strip()


def build_llm_client(
    settings: LLMSettings,
    *,
    env: Mapping[str, str] | None = None,
    max_retries: int = 3,
) -> Any:
    """Build the OpenAI SDK client or a `SplitLLMClient` based on `LLMSettings`.

    Args:
        settings: Validated LLM settings.
        env: Environment mapping for reading API keys; defaults to `os.environ`.
        max_retries: Maximum retry attempts on transient errors.

    Returns:
        Client exposing `.decisions.create(...)` and `.responses.parse(...)`.
    """

    source_env = os.environ if env is None else env
    timeout = float(settings.timeout_seconds)

    if settings.decision_provider == "openai" and settings.response_provider == "openai":
        from openai import OpenAI

        kwargs: dict[str, Any] = {"timeout": timeout, "max_retries": max_retries}
        if settings.decision_base_url:
            kwargs["base_url"] = settings.decision_base_url
        return OpenAI(**kwargs)

    openai_shared: Any | None = None

    def _get_openai() -> Any:
        nonlocal openai_shared
        if openai_shared is None:
            from openai import OpenAI

            openai_shared = OpenAI(timeout=timeout, max_retries=max_retries)
        return openai_shared

    if settings.decision_provider == "openai":
        decisions_adapter: Any = _get_openai().decisions
    elif settings.decision_provider == "gemini":
        decisions_adapter = GeminiDecisionsClient(
            api_key=_resolve_decision_api_key("gemini", settings.decision_base_url, source_env),
            base_url=settings.decision_base_url,
            timeout_seconds=timeout,
            max_retries=max(max_retries, 4),
        )
    elif settings.decision_provider == "jev":
        decisions_adapter = JevDecisionsClient(
            api_key=_resolve_decision_api_key("jev", settings.decision_base_url, source_env),
            base_url=settings.decision_base_url,
            timeout_seconds=timeout,
            max_retries=max(max_retries, 4),
        )
    elif settings.decision_provider == "openai_compat":
        decisions_adapter = LogprobDecisionsClient(
            api_key=_resolve_decision_api_key("openai_compat", settings.decision_base_url, source_env),
            base_url=settings.decision_base_url or "",
            timeout_seconds=timeout,
            max_retries=max(max_retries, 4),
        )
    else:
        raise ValueError(f"unsupported LLM_DECISION_PROVIDER: {settings.decision_provider}")

    if settings.response_provider == "openai":
        responses_adapter: Any = _get_openai().responses
    elif settings.response_provider == "openai_compat":
        if not settings.response_base_url:
            raise ValueError("LLM_RESPONSE_BASE_URL is required when LLM_RESPONSE_PROVIDER=openai_compat")
        responses_adapter = OpenAICompatResponsesClient(
            api_key=_resolve_response_api_key("openai_compat", settings.response_base_url, source_env),
            base_url=settings.response_base_url,
            timeout_seconds=timeout,
            max_retries=max(max_retries, 4),
        )
    else:
        raise ValueError(f"unsupported LLM_RESPONSE_PROVIDER: {settings.response_provider}")

    return SplitLLMClient(decisions=decisions_adapter, responses=responses_adapter)
