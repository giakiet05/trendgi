"""Shared pieces of every language model call: identities, judgements, usage and text helpers."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field

from trend_processor.config import LLMSettings

# Retries of one LLM call on connection errors, timeouts, 429 and 5xx; a backtest series once stopped on one drop.
LLM_MAX_RETRIES = 8
OK, REFUSED, INCOMPLETE = "OK", "REFUSED", "INCOMPLETE"
YES, NO = "YES", "NO"


@dataclass(frozen=True)
class CallIdentity:
    """Everything that changes an answer; part of the cache key and stored with every result.

    Attributes:
        provider: LLM provider.
        model: Model ID, so answers of two models are never mixed.
        reasoning_effort: Reasoning effort of written calls; empty for scored ones, which have no such setting.
        prompt_version: Version of the questions or instructions.
    """

    provider: str
    model: str
    reasoning_effort: str
    prompt_version: str

    @property
    def key(self) -> str:
        """Return a short stable hash of the identity."""

        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode("utf-8")).hexdigest()[:16]


def scoring_identity(settings: LLMSettings, prompt_version: str) -> CallIdentity:
    """Return the identity of a Decisions call."""

    return CallIdentity(settings.decision_provider, settings.resolved_decision_model, "", prompt_version)


def writing_identity(settings: LLMSettings, prompt_version: str) -> CallIdentity:
    """Return the identity of a Responses call."""

    return CallIdentity(settings.response_provider, settings.resolved_response_model, settings.reasoning_effort, prompt_version)


@dataclass(frozen=True)
class Judgement:
    """Answer of one Decisions question.

    Attributes:
        status: `OK` or `REFUSED`.
        choice: Selected value; None when refused.
        probabilities: Probability per choice value.
    """

    status: str
    choice: str | None = None
    probabilities: dict[str, float] = field(default_factory=dict)

    def of(self, value: str) -> float:
        """Return the probability of one choice; 0 when it is unknown."""

        return self.probabilities.get(value, 0.0)


def yes_no_question(name: str, statement: str) -> dict:
    """Shape a question that asks whether one statement is true; providers with a type of their own for it use that."""

    return {"type": "choice", "name": name, "instructions": statement, "choices": [
        {"value": YES, "description": "The statement is true."}, {"value": NO, "description": "The statement is not true."}]}


def judgement_from(answer: object | None) -> Judgement:
    """Convert one Decisions answer into a judgement; a refusal or a missing answer becomes `REFUSED`."""

    if answer is None or getattr(answer, "type", None) != "choice":
        return Judgement(REFUSED)
    return Judgement(OK, str(answer.choice), {str(entry.value): round(float(entry.probability), 6) for entry in answer.probabilities})


def ask(client: object, settings: LLMSettings, text: str, questions: Sequence[Mapping]) -> tuple[dict[str, Judgement], dict[str, int]]:
    """Ask choice questions about one text.

    Args:
        client: Client with a `decisions` adapter.
        settings: LLM settings.
        text: Evidence.
        questions: Question definitions.

    Returns:
        Judgement per question name and the token usage.

    Raises:
        Exception: The provider failed after the client's own retries.
    """

    response = client.decisions.create(model=settings.resolved_decision_model, input=text, questions=list(questions))
    answers = {answer.name: answer for answer in response.answers}
    return {question["name"]: judgement_from(answers.get(question["name"])) for question in questions}, sum_usage(response.usage)


def clip_text(text: str, limit: int) -> str:
    """Collapse whitespace and cut text to `limit` characters."""

    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def fatal_llm_error(error: BaseException) -> tuple[str, str] | None:
    """Classify non-retryable billing or authentication LLM failures for fail-fast handling.

    Args:
        error: Exception raised by an LLM client call.

    Returns:
        `(code, message)` for HTTP 402 or HTTP 401 errors; None for all other errors.
    """

    status_code = getattr(error, "status_code", None)
    if status_code == 402:
        return "LLM_CREDIT_EXHAUSTED", "LLM provider returned HTTP 402 (insufficient credit)"
    if status_code == 401:
        return "LLM_AUTH_FAILED", "LLM provider returned HTTP 401 (authentication failed)"
    return None


def sum_usage(*usages: object | None) -> dict[str, int]:
    """Sum token usage of several calls (Decisions and Responses share the usage shape)."""

    total = {"input_tokens": 0, "cached_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
    for usage in usages:
        if usage is None:
            continue
        total["input_tokens"] += usage.input_tokens
        total["cached_tokens"] += usage.input_tokens_details.cached_tokens
        total["output_tokens"] += usage.output_tokens
        total["reasoning_tokens"] += usage.output_tokens_details.reasoning_tokens
    return total


class LazyClient:
    """Create the configured client on first use, so a step without work needs no API key."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire settings and, in tests, a fake client."""

        self._settings = settings
        self._client = client

    def get(self) -> object:
        """Return the client."""

        if self._client is None:
            from trend_processor.processing.llm_clients import build_llm_client

            self._client = build_llm_client(self._settings, max_retries=LLM_MAX_RETRIES)
        return self._client
