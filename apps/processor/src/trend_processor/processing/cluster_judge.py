"""Ask the language model whether a cluster is one story, advertising, or an existing topic (MATCH_TOPICS).

One Decisions call per cluster. The model only scores fixed choices, so it cannot invent a topic.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from trend_processor.config import LLMSettings
from trend_processor.processing.llm_common import (
    REFUSED,
    YES,
    CallIdentity,
    LazyClient,
    ask,
    clip_text,
    scoring_identity,
    yes_no_question,
)
from trend_processor.processing.matching import ClusterVerdict

PROMPT_VERSION = "cluster-judge-v4"
POST_CHARS = 400
ANCHOR_CHARS = 160
ANCHORS_SHOWN = 2
# Names of the topics merged into an existing topic, so the parts it took in are recognised as its own.
NAMES_SHOWN = 5

KIND_QUESTION = {
    "type": "choice",
    "name": "kind",
    "instructions": (
        "The input describes a new cluster of social media posts made by automatic clustering. Judge what the main body "
        "of posts is about."
    ),
    "choices": [
        {"value": "ONE_STORY", "description": (
            "Most posts are about one specific event, case, competition or matter, including its later developments and "
            "reactions."
        )},
        {"value": "NAMED_OCCASION", "description": (
            "Most posts are about one happening that has its own name and a limited time: a holiday, festival, season of a "
            "show, tournament, one season of one sports league, exam, storm, release or online challenge of this year. The "
            "posts may come from many separate people and places, or cover different matches and teams of that one league. "
            "It must be something that starts and ends."
        )},
        {"value": "ONE_FIELD", "description": (
            "Posts share a field or theme but are about many separate events, cases or people. This includes subjects people "
            "post about without end, such as gold or coin prices, stocks, weather, health, traffic or crime news, and a sport "
            "in general or several of its leagues together, even when most posts use the same word."
        )},
        {"value": "MIXED", "description": (
            "Posts have no common event and no common field."
        )},
    ],
}
# Answers that let a cluster become a topic: one event, or one named occasion such as Halloween 2026.
STORY_KINDS = ("ONE_STORY", "NAMED_OCCASION")
ADVERTISING_QUESTION = {
    "type": "choice",
    "name": "advertising",
    "instructions": (
        "Judge who is speaking in most of the sample posts and why. Naming a brand or a product does not make a post "
        "advertising."
    ),
    "choices": [
        {"value": "ADVERTISING", "description": (
            "Most posts are published by or for a seller, brand, shop, agent or affiliate to promote its products, deals, "
            "vouchers, sales campaign or promotional event."
        )},
        {"value": "NOT_ADVERTISING", "description": (
            "Most posts are news, opinions, reactions or entertainment content, including the press or the public discussing "
            "a brand, product, scandal, boycott, price or business."
        )},
    ],
}
SAME_STATEMENT = (
    "Most posts of the new cluster are about the matter of existing topic {n}. The matter and the anchor posts were written "
    "when the topic began, so the cluster may show a later stage of it. A post is about the matter when it covers the same "
    "event, case, product, show or competition, including new developments, reactions, confirmation or denial, and another "
    "side of it. When the matter is a named event with a limited time, everything taking place inside that event counts: any "
    "match, team, performer, place, dish or decoration of it; but something it only affects, such as ticket prices, traffic "
    "or days off, does not. When the matter is an incident or a decision, what it leads to counts. A post is not about the "
    "matter when it only shares the field, a person, an organisation or a place with it."
)


# Added to the question about a topic other topics were merged into.
ALSO_COVERS_RULE = " Everything listed under 'Also covers' belongs to the matter."


@dataclass(frozen=True)
class ExistingTopic:
    """What the model reads about one existing topic.

    Attributes:
        topic_id: Topic ID (not sent).
        subject: Permanent main subject, or the topic's name while it has no identity yet.
        matter: Permanent main matter, or None.
        anchors: Texts of the posts that defined the topic.
        merged: Names of the topics merged into it.
    """

    topic_id: str
    subject: str
    matter: str | None = None
    anchors: Sequence[str] = ()
    merged: Sequence[str] = ()


@dataclass(frozen=True)
class ClusterInput:
    """Evidence about one cluster.

    Attributes:
        size: Posts of the cluster.
        posts: Sampled post texts.
        topics: Existing topics it may continue, in question order.
    """

    size: int
    posts: Sequence[str]
    topics: Sequence[ExistingTopic] = ()


@dataclass(frozen=True)
class JudgeResult:
    """Verdict on one cluster; `verdict` is None when the model refused a question, which counts as a failed call."""

    verdict: ClusterVerdict | None
    usage: dict[str, int]


class ClusterJudge(Protocol):
    """Judges clusters; tests inject a fake."""

    identity: CallIdentity

    def judge(self, cluster: ClusterInput) -> JudgeResult:
        """Judge one cluster.

        Raises:
            Exception: The provider failed after its own retries.
        """


def render_cluster(cluster: ClusterInput) -> str:
    """Render the evidence exactly as it is sent; also the cache key."""

    lines = [f"New cluster: {cluster.size} posts", "Sample posts:"]
    lines += [f"{index}. {clip_text(post, POST_CHARS)}" for index, post in enumerate(cluster.posts, start=1)]
    for number, topic in enumerate(cluster.topics, start=1):
        anchors = " | ".join(f'"{clip_text(anchor, ANCHOR_CHARS)}"' for anchor in topic.anchors[:ANCHORS_SHOWN])
        lines += [f"Existing topic {number}:", f"  Subject: {topic.subject}", f"  Matter: {topic.matter or '(not described yet)'}"]
        if topic.merged:
            lines.append(f"  Also covers: {'; '.join(topic.merged[:NAMES_SHOWN])}")
        lines.append(f"  Anchor posts: {anchors or '(none)'}")
    return "\n".join(lines)


def questions_for(topics: Sequence[ExistingTopic]) -> list[dict]:
    """Return the questions of one call: two about the cluster and one per existing topic."""

    return [KIND_QUESTION, ADVERTISING_QUESTION, *(
        yes_no_question(f"same_{n}", SAME_STATEMENT.format(n=n) + (ALSO_COVERS_RULE if topic.merged else "")) for n, topic in enumerate(topics, start=1))]


class LLMClusterJudge:
    """Cluster judge backed by the configured Decisions provider."""

    def __init__(self, settings: LLMSettings, client: object | None = None) -> None:
        """Wire settings and, in tests, a fake client."""

        self._settings = settings
        self._client = LazyClient(settings, client)
        self.identity = scoring_identity(settings, PROMPT_VERSION)

    def judge(self, cluster: ClusterInput) -> JudgeResult:
        """Judge one cluster; see `ClusterJudge.judge`."""

        answers, usage = ask(self._client.get(), self._settings, render_cluster(cluster), questions_for(cluster.topics))
        if any(answer.status == REFUSED for answer in answers.values()):
            return JudgeResult(None, usage)
        same = {topic.topic_id: answers[f"same_{n}"].of(YES) for n, topic in enumerate(cluster.topics, start=1)}
        # A tournament or a storm fits both answers, so the model may split its confidence between them.
        one_story = min(1.0, sum(answers["kind"].of(value) for value in STORY_KINDS))
        return JudgeResult(ClusterVerdict(one_story, answers["advertising"].of("ADVERTISING"), same), usage)
