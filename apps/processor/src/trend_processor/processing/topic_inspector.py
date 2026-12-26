"""Ask the language model the two questions of REVIEW_TOPICS: is a topic still about its matter, are two topics one."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_common import (
    OK,
    CallIdentity,
    LazyClient,
    ask,
    clip_text,
    scoring_identity,
)

PROMPT_VERSION = "topic-inspector-v1"
POST_CHARS = 400
PAIR_POSTS, PAIR_POST_CHARS = 10, 200
ANCHORS_SHOWN, ANCHOR_CHARS = 2, 160
MORE_THAN_HALF, THIRD_TO_HALF, UNDER_THIRD = "MORE_THAN_HALF", "THIRD_TO_HALF", "UNDER_THIRD"
SAME, PART, DIFFERENT = "SAME", "PART", "DIFFERENT"

MATTER_QUESTION = {
    "type": "choice",
    "name": "matter",
    "instructions": (
        "The topic above was given a fixed subject and matter when it was created. Read its current sample posts one by "
        "one and count those about that matter. Count broadly: a post counts when it mentions or clearly refers to the "
        "same event, case, product, show or competition, whether it reports, reviews, jokes, sells, asks or reacts, and "
        "also when it covers another participant, moment or consequence of it. Do not count posts about a different "
        "event, case, product or competition that only share the field. What part of the sample posts counts?"
    ),
    "choices": [
        {"value": MORE_THAN_HALF, "description": "More than half of the sample posts."},
        {"value": THIRD_TO_HALF, "description": "Between one third and one half of the sample posts."},
        {"value": UNDER_THIRD, "description": (
            "Less than one third of the sample posts; the topic is mostly about other things."
        )},
    ],
}
PAIR_QUESTION = {
    "type": "choice",
    "name": "pair",
    "instructions": (
        "Two topics were created separately by an automatic system. Decide whether they are the same story, so that one "
        "page should cover both. Compare their subject and matter first, then their posts."
    ),
    "choices": [
        {"value": SAME, "description": (
            "Both cover the same event, case, competition, show or matter as a whole, described in different words or at "
            "different stages, including its later developments and reactions."
        )},
        {"value": PART, "description": (
            "One is only a part of the other: a single sport, match, exhibit, performance or incident inside a larger "
            "event that the other topic covers as a whole."
        )},
        {"value": DIFFERENT, "description": (
            "Different events, cases or people, even if the field, place or kind of event is the same and even if some "
            "posts of one were wrongly placed in the other."
        )},
    ],
}


@dataclass(frozen=True)
class TopicView:
    """What the model reads about one topic.

    Attributes:
        subject: Permanent subject.
        matter: Permanent matter.
        posts: Texts of sampled current posts.
        anchors: Texts of the posts that defined the topic; only shown when comparing two topics.
    """

    subject: str
    matter: str
    posts: Sequence[str]
    anchors: Sequence[str] = ()


@dataclass(frozen=True)
class Inspection:
    """Answer to one question.

    Attributes:
        probabilities: Probability per choice; empty when the model refused, which counts as a failed call.
        usage: Token usage.
    """

    probabilities: dict[str, float] = field(default_factory=dict)
    usage: dict[str, int] = field(default_factory=dict)


class TopicInspector(Protocol):
    """Inspects topics; tests inject a fake."""

    identity: CallIdentity

    def matter(self, topic: TopicView) -> Inspection:
        """Judge how many posts of a topic are about its matter.

        Raises:
            Exception: The provider failed after its own retries.
        """

    def pair(self, first: TopicView, second: TopicView) -> Inspection:
        """Judge whether two topics are one story.

        Raises:
            Exception: The provider failed after its own retries.
        """


def render_matter(topic: TopicView) -> str:
    """Render the evidence of the matter question exactly as it is sent; also the cache key."""

    return "\n".join([f"Topic subject: {topic.subject}", f"Topic matter: {topic.matter}", "Current sample posts:",
                      *(f"{number}. {clip_text(post, POST_CHARS)}" for number, post in enumerate(topic.posts, start=1))])


def render_pair(first: TopicView, second: TopicView) -> str:
    """Render the evidence of the pair question exactly as it is sent; also the cache key."""

    lines = []
    for number, topic in enumerate((first, second), start=1):
        lines += [f"Topic {number}:", f"  Subject: {topic.subject}", f"  Matter: {topic.matter}", "  Posts that defined it:"]
        lines += [f"  - {clip_text(post, ANCHOR_CHARS)}" for post in topic.anchors[:ANCHORS_SHOWN]]
        lines.append("  Current posts:")
        lines += [f"  - {clip_text(post, PAIR_POST_CHARS)}" for post in topic.posts[:PAIR_POSTS]]
    return "\n".join(lines)


class LLMTopicInspector:
    """Topic inspector backed by the configured Decisions provider."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire settings and, in tests, a fake client."""

        self._settings = settings
        self._client = LazyClient(settings, client)
        self.identity = scoring_identity(settings, PROMPT_VERSION)

    def matter(self, topic: TopicView) -> Inspection:
        """Judge a topic; see `TopicInspector.matter`."""

        return self._ask(render_matter(topic), MATTER_QUESTION)

    def pair(self, first: TopicView, second: TopicView) -> Inspection:
        """Judge a pair; see `TopicInspector.pair`."""

        return self._ask(render_pair(first, second), PAIR_QUESTION)

    def _ask(self, text: str, question: dict) -> Inspection:
        """Ask one question and keep the probability of every choice."""

        answers, usage = ask(self._client.get(), self._settings, text, [question])
        answer = answers[question["name"]]
        if answer.status != OK:
            return Inspection({}, usage)
        return Inspection({choice["value"]: answer.of(choice["value"]) for choice in question["choices"]}, usage)
