"""Pure rules of REVIEW_TOPICS: which topics and pairs to ask about, and what an answer means.

The rules never take a topic down or merge one by themselves. They keep the number of questions small; the language
model decides, and an unsure answer changes nothing for good.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass

import numpy as np

from trend_processor.worker.schemas import ReviewParameters

# Kinds of check stored in `topic_checks`.
MATTER, PAIR = "MATTER", "PAIR"
# Outcomes. `WATCH` and `FAILED` are asked again by the next run; a watched topic also gets no loose posts meanwhile.
KEPT, REMOVED, WATCH, FAILED = "KEPT", "REMOVED", "WATCH", "FAILED"
MERGED, DIFFERENT, UNSURE = "MERGED", "DIFFERENT", "UNSURE"
# Why a topic was checked.
CLUSTER_DROPPED, PENDING, SCHEDULED = "CLUSTER_DROPPED", "PENDING", "SCHEDULED"
# Why a topic left the active list; stored in `topics.removed.reason`.
OFF_MATTER, DUPLICATE = "OFF_MATTER", "DUPLICATE"
# Fewer posts say nothing about a topic, and it cannot open a trend anyway.
MIN_POSTS = 10


@dataclass(frozen=True)
class Pair:
    """Two topics that may be the same story.

    Attributes:
        keep: Older topic, which survives a merge.
        drop: Younger topic.
        similarity: Cosine of their centered mean vectors.
        shared: Share of the smaller topic's recent posts that the other topic also held at some time.
    """

    keep: str
    drop: str
    similarity: float
    shared: float


def reasons_to_check(*, runs_before: int, dropped_now: bool, dropped_streak: int, last_outcome: str | None,
                     params: ReviewParameters) -> list[str]:
    """Return why a topic must be checked in this run; empty when it need not be.

    Args:
        runs_before: Earlier runs the topic was seen in; 1 in its second run.
        dropped_now: The cluster holding most of its posts was dropped in this run as not one story.
        dropped_streak: Runs in a row that happened, this one included.
        last_outcome: Outcome of its latest check, or None.
        params: Review rules.

    Returns:
        Reasons, most telling first.
    """

    reasons = []
    if dropped_now and (runs_before < params.new_topic_runs or dropped_streak % params.dropped_runs == 0):
        reasons.append(CLUSTER_DROPPED)
    if last_outcome in (WATCH, FAILED):
        reasons.append(PENDING)
    if runs_before >= 1 and (runs_before - 1) % params.recheck_runs == 0:
        reasons.append(SCHEDULED)
    return reasons


def judge_matter(more_than_half: float, under_third: float, min_probability: float) -> str:
    """Turn an answer into an outcome.

    Only a topic that is mostly something else goes. One with a third to half of its posts on its matter is a real story
    in a broad cluster (the Binance hack among daily Bitcoin comments): it is watched, because taking it down loses the story.

    Args:
        more_than_half: Probability that most sample posts are about the matter.
        under_third: Probability that fewer than a third are.
        min_probability: Probability an answer needs to count as sure.

    Returns:
        `KEPT`, `REMOVED` or `WATCH`.
    """

    if under_third >= min_probability:
        return REMOVED
    return KEPT if more_than_half >= min_probability else WATCH


def judge_pair(same: float, min_probability: float) -> str:
    """Turn an answer into an outcome: merge, remember as different (or only a part), or ask again next run."""

    if same >= min_probability:
        return MERGED
    return DIFFERENT if round(1 - same, 6) >= min_probability else UNSURE


def find_pairs(topic_ids: Sequence[str], centered: np.ndarray, held: Mapping[str, Set[str]], known_different: Set[frozenset[str]],
               params: ReviewParameters) -> list[Pair]:
    """Find pairs of topics close enough to ask about.

    Two signals, because either alone misses real duplicates: split halves of one concert were only 0.63 alike but had
    traded a third of their posts.

    Args:
        topic_ids: Topics, oldest first.
        centered: Their centered unit vectors, same order.
        held: Documents each topic held in any recent run.
        known_different: Pairs the language model already called different.
        params: Review rules.

    Returns:
        Pairs, most alike first.
    """

    pairs = []
    similarity = centered @ centered.T
    for later in range(len(topic_ids)):
        for earlier in range(later):
            keep, drop = topic_ids[earlier], topic_ids[later]
            if frozenset((keep, drop)) in known_different:
                continue
            left, right = held.get(keep, frozenset()), held.get(drop, frozenset())
            shared = len(left & right) / min(len(left), len(right)) if left and right else 0.0
            alike = round(float(similarity[earlier, later]), 6)
            if alike >= params.pair_min_similarity or shared >= params.pair_min_shared:
                pairs.append(Pair(keep, drop, alike, shared))
    return sorted(pairs, key=lambda pair: (-pair.similarity, pair.keep, pair.drop))


def merge_events(kept: Sequence[Mapping], added: Sequence[Mapping], *, from_topic: str, check_id: str) -> list[dict]:
    """Bring the developments of a merged topic into the surviving one.

    Only days the surviving topic has nothing on are taken: both topics usually described the same facts in other
    words, and showing both would tell every development twice.

    Args:
        kept: Events of the surviving topic.
        added: Events of the merged topic.
        from_topic: Merged topic.
        check_id: Check that merged them; undoing it takes these events out again.

    Returns:
        Events in order of their day.
    """

    days = {event.get("date") for event in kept}
    moved = [{**event, "moved_from": from_topic, "moved_by": check_id} for event in added if event.get("date") and event["date"] not in days]

    def day(event: Mapping) -> str:
        """Return the day of an event, or the day it was recorded when it has none."""

        seen = event.get("first_seen_at")
        return event.get("date") or (seen.date().isoformat() if seen else "")

    return sorted((*(dict(event) for event in kept), *moved), key=day)
