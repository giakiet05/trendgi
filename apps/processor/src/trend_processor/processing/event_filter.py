"""Ask the language model which new developments of a topic are worth recording, and whether the main one is missing.

The writer sees the recorded events and still writes some of them again in other words, or writes down what people
expect. A second, cheaper look at each event catches both; the code can only match identical text. Now and then the writer also tells a major
happening in the summary only, which the same call notices.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_common import (
    OK,
    YES,
    CallIdentity,
    LazyClient,
    ask,
    clip_text,
    scoring_identity,
    yes_no_question,
)

PROMPT_VERSION = "event-filter-v2"
EVENT_CHARS = 400

# Said once in the evidence, so the two questions about each event can stay short.
RULES = (
    "A new event was already told when a recorded event, or a new event listed before it, reports the same happening, decision, "
    "result or statement, even in other words, under another date or with a small extra detail. A later stage, another result, "
    "an updated figure or the action of someone else is not the same.\n"
    "A new event is only a view when it reports no concrete happening: what unnamed people or the public in general expect, fear, "
    "praise, criticize or ask, or how posts, news and media cover the topic. Something a named person or organization did, "
    "decided, announced or stated is a happening, and so are results, prices and official figures."
)


@dataclass(frozen=True)
class EventVerdict:
    """Probabilities about one new event.

    Attributes:
        repeat: It was already told.
        view: It reports no concrete happening.
    """

    repeat: float
    view: float


@dataclass(frozen=True)
class EventVerdicts:
    """Answer for all new events of one writing.

    Attributes:
        verdicts: One verdict per new event, in order; empty when the model refused any question, which counts as a failed call.
        missing: Probability that the summary tells a major happening no event states.
        usage: Token usage.
    """

    verdicts: tuple[EventVerdict, ...] = ()
    missing: float = 0.0
    usage: dict[str, int] = field(default_factory=dict)


class EventFilter(Protocol):
    """Judges new events; tests inject a fake."""

    identity: CallIdentity

    def check(self, subject: str, matter: str, recorded: Sequence[Mapping], new: Sequence[Mapping], summary: str) -> EventVerdicts:
        """Judge the new events of one topic against its recorded ones and the summary written with them.

        Raises:
            Exception: The provider failed after its own retries.
        """


def render_events(subject: str, matter: str, recorded: Sequence[Mapping], new: Sequence[Mapping], summary: str) -> str:
    """Render the evidence exactly as it is sent; also the cache key."""

    def line(event: Mapping) -> str:
        """Return the day and text of one event."""

        return f"[{event.get('date') or 'undated'}] {clip_text(event['text'], EVENT_CHARS)}"

    return "\n".join([f"Topic subject: {subject}", f"Topic matter: {matter}", RULES, "Recorded events:",
                      *([f"- {line(event)}" for event in recorded] or ["(none yet)"]), "New events:",
                      *(f"{number}. {line(event)}" for number, event in enumerate(new, start=1)),
                      f"Written summary: {summary}"])


def event_questions(count: int) -> list[dict]:
    """Return the two questions about each new event, numbered as `render_events` lists them, and the one about the summary."""

    return [question for number in range(1, count + 1) for question in (
        yes_no_question(f"repeat_{number}", f"New event {number} was already told."),
        yes_no_question(f"view_{number}", f"New event {number} is only a view."))] + [
            yes_no_question("missing", "The written summary reports a major happening of the topic that no recorded or new event states.")]


def worth_recording(new: Sequence[Mapping], verdicts: Sequence[EventVerdict], min_probability: float) -> list[Mapping]:
    """Drop the events the model is sure were already told or are only a view.

    Args:
        new: New events.
        verdicts: One verdict per event; empty keeps every event.
        min_probability: Probability from which an answer counts.

    Returns:
        The events to record, in order.
    """

    if not verdicts:
        return list(new)
    return [event for event, verdict in zip(new, verdicts, strict=True) if max(verdict.repeat, verdict.view) < min_probability]


class LLMEventFilter:
    """Event filter backed by the configured Decisions provider."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire settings and, in tests, a fake client."""

        self._settings = settings
        self._client = LazyClient(settings, client)
        self.identity = scoring_identity(settings, PROMPT_VERSION)

    def check(self, subject: str, matter: str, recorded: Sequence[Mapping], new: Sequence[Mapping], summary: str) -> EventVerdicts:
        """Ask every question in one call; see `EventFilter.check`."""

        answers, usage = ask(self._client.get(), self._settings, render_events(subject, matter, recorded, new, summary),
                             event_questions(len(new)))
        if any(answer.status != OK for answer in answers.values()):
            return EventVerdicts(usage=usage)
        return EventVerdicts(tuple(EventVerdict(answers[f"repeat_{number}"].of(YES), answers[f"view_{number}"].of(YES))
                                   for number in range(1, len(new) + 1)), answers["missing"].of(YES), usage)
