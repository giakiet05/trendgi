"""The rules under test, old and new, as pure functions. The old ones call the pipeline's own code."""

import common  # noqa: F401  (puts the pipeline on the import path)
from trend_processor.processing.cluster_judge import STORY_KINDS
from trend_processor.processing.matching import DROPPED, NOT_ONE_STORY, ClusterVerdict, Decision, Proposal, decide_with_llm
from trend_processor.processing.review_rules import DIFFERENT, KEPT, MERGED, REMOVED, UNSURE, WATCH, judge_matter, judge_pair
from trend_processor.worker.schemas import MatchingParameters

THRESHOLD, HALF, THIRD, POST_THRESHOLD = 0.7, 1 / 2, 1 / 3, 0.5
# Stay apart but ask again in the next run.
APART = "APART"
MATCHING = MatchingParameters()


def pair_old(answer, shared):
    """Return what the rule in use does with an answer about two topics; `shared` is ignored by it."""

    return judge_pair(answer["SAME"], THRESHOLD)


def pair_new(answer, shared):
    """Return what the agreed rule does with an answer about two topics.

    From half of the smaller topic's posts on, "same" and "part" both end in a merge, so their probabilities add up.

    Args:
        answer: Probability of `SAME`, `PART` and `DIFFERENT`.
        shared: Share of the smaller topic's posts the other one held too.

    Returns:
        `MERGED`, `DIFFERENT` (never asked again), `APART` (a part with few common posts, asked again) or `UNSURE`.
    """

    merge = answer["SAME"] + (answer["PART"] if shared >= HALF else 0.0)
    if round(merge, 6) >= THRESHOLD:
        return MERGED
    if answer["DIFFERENT"] >= THRESHOLD:
        return DIFFERENT
    return APART if round(answer["SAME"] + answer["PART"], 6) >= THRESHOLD else UNSURE


def replay_pairs(rows, answers, rule, *, watched=True, same_name=True, gone=(), shared_key="shared"):
    """Ask about pairs run by run and carry out the answers.

    Only what the answers themselves change is replayed: a merged topic is not asked about again and a pair called
    different is remembered. Clusters, posts and checks stay as the stored series had them.

    Args:
        rows: Pair rows of one series, ordered by run and then by similarity.
        answers: `{row id: probabilities}`; a row without an answer counts as a failed call and is asked again.
        rule: `pair_old` or `pair_new`.
        watched: Also compare topics that are watched.
        same_name: Also compare topics with the same name that neither similarity nor common posts bring together.
        gone: Topics that do not exist in this replay, because their cluster joined an older topic instead.
        shared_key: Which share of common posts the rule reads, `shared` or `shared_cluster`.

    Returns:
        `(asked, merges)`: asked row IDs, and rows that ended in a merge.
    """

    removed, different, asked, merges, changed, run = set(gone), set(), [], [], set(), None
    for row in rows:
        if row["run"] != run:
            run, changed = row["run"], set()
        pair = frozenset((row["keep"], row["drop"]))
        if pair & removed or pair in different or not (watched or row["sound"]) or not (same_name or row["near"]):
            continue
        asked.append(row["id"])
        if row["id"] not in answers:
            continue
        outcome = rule(answers[row["id"]], row[shared_key])
        if outcome == DIFFERENT:
            different.add(pair)
        elif outcome == MERGED and not changed & pair:
            merges.append(row)
            removed.add(row["drop"])
            changed |= pair
    return asked, merges


def verdict_of(answers, topic_ids):
    """Turn the raw answers of one cluster call into the pipeline's verdict."""

    return ClusterVerdict(min(1.0, sum(answers["kind"][value] for value in STORY_KINDS)), answers["advertising"]["ADVERTISING"],
                          {topic_id: answers[f"same_{number}"]["SAME"] for number, topic_id in enumerate(topic_ids, start=1)})


def cluster_old(verdict, compared):
    """Decide a cluster with the rule in use.

    Args:
        verdict: `ClusterVerdict`.
        compared: Stored rows of the topics it was compared with (`topic_id`, `shared`, `cluster_share`, `topic_share`, `similarity`).
    """

    proposals = [Proposal(row["topic_id"], row["shared"], row["cluster_share"], row["topic_share"], row["similarity"]) for row in compared]
    return decide_with_llm(verdict, proposals, "new", MATCHING)


def cluster_new(verdict, compared, regrouped):
    """Decide a cluster with the agreed rule: in the first clustering, a cluster that is not one story waits for the second."""

    if not regrouped and verdict.one_story < THRESHOLD:
        return Decision(DROPPED, reason=NOT_ONE_STORY)
    return cluster_old(verdict, compared)


def matter_old(answer):
    """Return what one answer to the question in use says about a topic."""

    return judge_matter(answer["MORE_THAN_HALF"], answer["UNDER_THIRD"], THRESHOLD)


def matter_new(probabilities):
    """Count the posts that belong to the topic and return `(outcome, share)`.

    Args:
        probabilities: One probability per post that it is about the topic's matter.
    """

    share = sum(value >= POST_THRESHOLD for value in probabilities) / len(probabilities)
    return outcome_of(share), share


def outcome_of(share):
    """Return the outcome a share of on-matter posts leads to."""

    return KEPT if share > HALF else WATCH if share >= THIRD else REMOVED


def truth_of(marks):
    """Judge a sample from its hand labels.

    Args:
        marks: One of True, False or None (cannot tell) per post.

    Returns:
        True or False when most posts are or are not about the topic whatever the unclear ones are, otherwise None.
    """

    yes, unclear = sum(mark is True for mark in marks), sum(mark is None for mark in marks)
    if yes > HALF * len(marks):
        return True
    return False if yes + unclear <= HALF * len(marks) else None
