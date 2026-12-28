"""Pure rules of REVIEW_TOPICS: which topics and pairs to ask about, and what an answer means.

The rules never take a topic down or merge one by themselves. They keep the number of questions small; the language
model decides, and an unsure answer changes nothing for good.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass

import numpy as np

from trend_processor.processing.timeline import event_day, free_places
from trend_processor.worker.schemas import ReviewParameters

# Kinds of check stored in `topic_checks`.
MATTER, PAIR, NAME = "MATTER", "PAIR", "NAME"
# Outcomes. `WATCH` and `FAILED` are asked again by the next run.
KEPT, REMOVED, WATCH, FAILED = "KEPT", "REMOVED", "WATCH", "FAILED"
MERGED, DIFFERENT, UNSURE = "MERGED", "DIFFERENT", "UNSURE"
# One story by the answer, but a user decided something about one of the topics, so nothing is merged.
HELD = "HELD"
# Why a topic was checked.
CLUSTER_DROPPED, PENDING, SCHEDULED = "CLUSTER_DROPPED", "PENDING", "SCHEDULED"
# The topic was created in this run, or taken down before and matched again in this run.
NEW_TOPIC, RETURNED = "NEW_TOPIC", "RETURNED"
# Two topics carry the same name, which merges them without a question.
IDENTICAL_NAME = "IDENTICAL_NAME"
# Why a topic left the active list; stored in `topics.removed.reason`.
OFF_MATTER, DUPLICATE = "OFF_MATTER", "DUPLICATE"
# Fewer posts say nothing about a topic, and it cannot open a trend anyway.
MIN_POSTS = 10
# A topic that passed a check before goes only after this many runs in a row found it off its matter.
LOW_RUNS_TO_REMOVE = 2
# Share of the sample posts about the matter: above the first a topic passes, from the second on it is watched.
KEEP_ABOVE, WATCH_FROM = 1 / 2, 1 / 3
# Answers about a pair, as `topic_inspector` asks for them; the first topic is the one listed first.
_SAME, _DIFFERENT = "SAME", "DIFFERENT"
_FIRST_IN_SECOND, _SECOND_IN_FIRST = "FIRST_IN_SECOND", "SECOND_IN_FIRST"


@dataclass(frozen=True)
class Pair:
    """Two topics that may be the same story.

    Attributes:
        keep: Older topic, which survives a merge unless the younger one is the wider story.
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


def judge_matter(on_matter: float) -> str:
    """Turn the share of sampled posts that are about the matter into an outcome.

    Only a topic that is mostly something else goes. One with a third to half of its posts on its matter is a real story
    in a broad cluster (the Binance hack among daily Bitcoin comments): it is watched, because taking it down loses the story.

    Args:
        on_matter: Share of the sample posts about the matter, 0 to 1.

    Returns:
        `KEPT` above half, `WATCH` from a third to half, `REMOVED` below.
    """

    if on_matter > KEEP_ABOVE:
        return KEPT
    return WATCH if on_matter >= WATCH_FROM else REMOVED


@dataclass(frozen=True)
class MatterVerdict:
    """What a matter check does to a topic.

    Attributes:
        outcome: `KEPT`, `REMOVED`, `WATCH` or `FAILED`.
        passed: Whether the topic has passed a check since it was created or came back.
        low_runs: Checks in a row that found it off its matter.
    """

    outcome: str
    passed: bool
    low_runs: int


def settle_matter(answer: str, before: Mapping | None, *, returned: bool = False) -> MatterVerdict:
    """Weigh the answer of one check against the earlier ones.

    Every topic is asked in every run, so one odd answer must not take down a story that has been sound: a topic that
    passed before goes only after two such answers in a row. A topic that never passed has nothing in its favour and
    goes at once. One that was taken down and is matched again must pass right away, otherwise it stays down.

    Args:
        answer: `KEPT`, `REMOVED`, `WATCH` or `FAILED` of this check alone.
        before: `topics.check` left by the previous check, or None.
        returned: The topic was taken down earlier and matched again in this run.

    Returns:
        What happens to the topic.
    """

    if returned:
        return MatterVerdict(KEPT, True, 0) if answer == KEPT else MatterVerdict(REMOVED, False, 0)
    known = before or {}
    passed = bool(known.get("passed", known.get("outcome") == KEPT))
    low_runs = int(known.get("low_runs") or 0)
    if answer == FAILED:
        return MatterVerdict(FAILED, passed, low_runs)
    if answer != REMOVED:
        return MatterVerdict(answer, passed or answer == KEPT, 0)
    low_runs += 1
    return MatterVerdict(WATCH if passed and low_runs < LOW_RUNS_TO_REMOVE else REMOVED, passed, low_runs)


def cleared(topic: Mapping) -> bool:
    """Return whether the latest check found the topic about its matter, which it needs to open a trend."""

    return (topic.get("check") or {}).get("outcome") == KEPT


def judge_pair(answer: Mapping[str, float], min_probability: float) -> str:
    """Turn an answer about two topics into an outcome.

    One big event is one topic, so a topic that is only a part of the other is merged like one that tells the same story.

    Args:
        answer: Probability of `SAME`, `FIRST_IN_SECOND`, `SECOND_IN_FIRST` and `DIFFERENT`.
        min_probability: Probability an answer needs to count as sure.

    Returns:
        `MERGED`, `DIFFERENT` (never asked again) or `UNSURE` (asked again next run).
    """

    if round(answer[_SAME] + answer[_FIRST_IN_SECOND] + answer[_SECOND_IN_FIRST], 6) >= min_probability:
        return MERGED
    return DIFFERENT if answer[_DIFFERENT] >= min_probability else UNSURE


def younger_is_wider(answer: Mapping[str, float]) -> bool:
    """Tell whether the older topic, listed first, is most likely only a part of the younger one.

    The wider topic survives a merge, otherwise a whole event would live on under the name of one of its parts. When the
    answer does not say which one is wider, the older topic stays.
    """

    return answer[_FIRST_IN_SECOND] > max(answer[_SAME], answer[_SECOND_IN_FIRST])


def seen_from_other_side(answer: Mapping[str, float]) -> dict[str, float]:
    """Return an answer about a pair as if the two topics had been listed the other way round."""

    return {**answer, _FIRST_IN_SECOND: answer[_SECOND_IN_FIRST], _SECOND_IN_FIRST: answer[_FIRST_IN_SECOND]}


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
    words, and showing both would tell every development twice. A day takes no more than the timeline allows, and nothing of
    the surviving topic is pushed out, so undoing the merge only has to take the moved events away.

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
    return sorted((*(dict(event) for event in kept), *free_places(kept, moved, replace=False)[1]), key=event_day)
