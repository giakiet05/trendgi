"""Ask the language model the two questions of REVIEW_TOPICS: is a topic still about its matter, are two topics one."""

from __future__ import annotations

from collections.abc import Sequence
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

PROMPT_VERSION = "topic-inspector-v3"
POST_CHARS = 400
PAIR_POSTS, PAIR_POST_CHARS = 10, 200
ANCHORS_SHOWN, ANCHOR_CHARS = 2, 160
# Share of the sample posts that are about the topic's matter; a post counts from this probability on.
ON_MATTER, POST_COUNTS_FROM = "ON_MATTER", 0.5
SAME, DIFFERENT = "SAME", "DIFFERENT"
# Which of the two topics is a part of the other.
FIRST_IN_SECOND, SECOND_IN_FIRST = "FIRST_IN_SECOND", "SECOND_IN_FIRST"

# Said once in the evidence, so the question about each post can stay short.
MATTER_RULE = (
    "A post counts when it mentions or clearly refers to the same event, case, product, show or competition as the topic's "
    "matter, whether it reports, reviews, jokes, sells, asks or reacts, and also when it covers another participant or moment "
    "of it. When the matter is a named event with a limited time, everything taking place inside that event counts, but "
    "something it only affects, such as ticket prices, traffic or days off, does not. When the matter is an incident or a "
    "decision, what it leads to counts. A post about a different event, case, product or competition that only shares the "
    "field does not count."
)
# Only a named event may hold another topic; a tension, a person or a field would otherwise swallow every incident around it.
_INSIDE = (
    "Topic {inner} takes place inside topic {outer}, and topic {outer} is a named event with a limited time, such as a holiday "
    "of one year, a festival, a tournament, one season of a league or a show, an exhibition or a summit: topic {inner} is one "
    "sport, match, team, exhibit, performance, performer, place, dish or incident of that event. Do not choose this when topic "
    "{outer} is a person, a company, a conflict, a trend or a field, or when the event only affects topic {inner}, as with "
    "ticket prices or days off."
)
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
        {"value": FIRST_IN_SECOND, "description": _INSIDE.format(inner=1, outer=2)},
        {"value": SECOND_IN_FIRST, "description": _INSIDE.format(inner=2, outer=1)},
        {"value": DIFFERENT, "description": (
            "Different events, cases or people, even if the field, place, person or kind of event is the same, even if one "
            "led to the other, and even if some posts of one were wrongly placed in the other."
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
        probabilities: Probability per choice, or the share of posts under `ON_MATTER`; empty when the model refused,
            which counts as a failed call.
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


def matter_questions(posts: int) -> list[dict]:
    """Return one yes-or-no question per sampled post, numbered as `render_matter` lists them."""

    return [yes_no_question(f"post_{number}", f"Post {number} counts as being about the topic's matter.") for number in range(1, posts + 1)]


def render_matter(topic: TopicView) -> str:
    """Render the evidence of the matter questions exactly as it is sent; also the cache key."""

    return "\n".join([f"Topic subject: {topic.subject}", f"Topic matter: {topic.matter}", MATTER_RULE, "Posts:",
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
        """Ask about every post and count; see `TopicInspector.matter`.

        Models judge one post well but count badly, so the counting is done here. One refused post fails the call.
        """

        questions = matter_questions(len(topic.posts))
        answers, usage = ask(self._client.get(), self._settings, render_matter(topic), questions)
        if not questions or any(answer.status != OK for answer in answers.values()):
            return Inspection({}, usage)
        return Inspection({ON_MATTER: sum(answer.of(YES) >= POST_COUNTS_FROM for answer in answers.values()) / len(questions)}, usage)

    def pair(self, first: TopicView, second: TopicView) -> Inspection:
        """Judge a pair; see `TopicInspector.pair`."""

        answers, usage = ask(self._client.get(), self._settings, render_pair(first, second), [PAIR_QUESTION])
        answer = answers[PAIR_QUESTION["name"]]
        if answer.status != OK:
            return Inspection({}, usage)
        return Inspection({choice["value"]: answer.of(choice["value"]) for choice in PAIR_QUESTION["choices"]}, usage)
