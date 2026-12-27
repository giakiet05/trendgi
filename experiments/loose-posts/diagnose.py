"""Explain the comparison: where flips and jumps come from and how often a loose post is on its topic's story.

These numbers were added after the first results were seen. They explain the outcome and take no part in the decision.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from simulate import (
    NO_POSTS,
    UNKNOWN,
    Replay,
    check_knowledge,
    measure_jumps,
    stored_outcomes,
)
from trend_processor.processing.review_rules import KEPT, WATCH
from trend_processor.processing.trend_rules import ENDED

NOISE = "noise"


def share_band(topic: Mapping) -> str:
    """Return the band of a topic's loose share in one run."""

    total = topic["loose"] + topic["cluster"]
    share = topic["loose"] / total if total else 0.0
    return "0%" if not share else "under 10%" if share < 0.1 else "10-25%" if share < 0.25 else "25-50%" if share < 0.5 else "50% and more"


def watch_after_kept(runs: Sequence[Mapping]) -> dict[str, dict[str, int]]:
    """Count, by loose share, how often a topic that had just passed was watched in its next check."""

    last: dict[str, str] = {}
    bands: dict[str, dict[str, int]] = {}
    for run, outcomes in zip(runs, stored_outcomes(runs), strict=True):
        for topic_id, outcome in outcomes.items():
            if last.get(topic_id) == KEPT and outcome in (KEPT, WATCH):
                band = bands.setdefault(share_band(run["topics"].get(topic_id, NO_POSTS)), {"checks": 0, "watched": 0})
                band["checks"] += 1
                band["watched"] += outcome == WATCH
            last[topic_id] = outcome
    return bands


def open_runs(base: Replay, other: Replay, runs: Sequence[Mapping]) -> dict:
    """Describe the runs in which a trend of the current rules was open.

    Args:
        base: Replay of the current rules.
        other: Replay without loose posts.
        runs: Exported runs.

    Returns:
        Number of open runs, those with no post in 24 hours under both, those whose topic had no cluster, and the loose
        share of all 24-hour counts.
    """

    result: Counter[str] = Counter()
    for run, rows, others in zip(runs, base.rows, other.rows, strict=True):
        for topic_id, row in rows.items():
            if not row["trend_id"] or row["trend_status"] == ENDED:
                continue
            bare = others.get(topic_id, {}).get("posts_24h", 0)
            result.update({"open_runs": 1, "empty_today": row["posts_24h"] == 0, "empty_without_loose": bare == 0, "posts": row["posts_24h"],
                           "loose_posts": row["posts_24h"] - bare, "no_cluster": not run["topics"].get(topic_id, NO_POSTS)["cluster"]})
    return dict(result)


def jump_causes(base: Replay, other: Replay, runs: Sequence[Mapping]) -> dict[str, int]:
    """Split the large jumps left without loose posts by whether they are new and whether the topic lost its cluster.

    Args:
        base: Replay of the current rules, which decides the pairs of runs looked at.
        other: Replay without loose posts.
        runs: Exported runs.

    Returns:
        Large jumps by `had` or `new` and by `no_cluster` or `clusters`.
    """

    causes: Counter[str] = Counter()
    for position in range(1, len(runs)):
        # One pair of runs at a time, so the jumps of every topic can be told apart.
        pair = [Replay(rows=replay.rows[position - 1:position + 1]) for replay in (base, other)]
        before = measure_jumps(pair[0], pair[0])["large_per_topic"]
        for topic_id in measure_jumps(*pair)["large_per_topic"]:
            held = all(run["topics"].get(topic_id, NO_POSTS)["cluster"] for run in runs[position - 1:position + 1])
            causes[f"{'had' if topic_id in before else 'new'}_{'clusters' if held else 'no_cluster'}"] += 1
    return dict(sorted(causes.items()))


def opening_evidence(other: Replay, runs: Sequence[Mapping]) -> dict[str, int]:
    """Count how the pass that let each trend open is known: the stored answer without loose posts, or an assumption."""

    kinds = Counter(check_knowledge(runs[trend.opened], trend.topic_id) for trend in other.trends)
    return {"assumed": kinds[UNKNOWN], "known": sum(kinds.values()) - kinds[UNKNOWN]}


def label_precision(runs: Sequence[Mapping], items: Mapping, labels: Mapping[str, str], names: Mapping[str, str]) -> dict:
    """Count how many labeled posts of a topic carry the story most of its cluster posts carry over the whole series.

    Args:
        runs: Exported runs.
        items: Exported topic per item.
        labels: Label per content item, unsure ones left out.
        names: Topic names.

    Returns:
        Per topic that is mostly one labeled story: the story, and on-story and total posts for cluster and loose posts.
    """

    seen: dict[str, dict[bool, Counter[str]]] = {}
    for run in runs:
        for index, topic_id, loose, _excluded in items["runs"][run["run_id"]]:
            label = labels.get(items["ids"][index])
            if topic_id and label:
                seen.setdefault(topic_id, {False: Counter(), True: Counter()})[bool(loose)][label] += 1
    result = {}
    for topic_id, counts in seen.items():
        if not counts[False]:
            continue
        story = max(sorted(counts[False]), key=lambda label: counts[False][label])
        if story != NOISE:
            result[names.get(topic_id, topic_id)] = {
                "story": story, "cluster_on": counts[False][story], "cluster_posts": counts[False].total(),
                "loose_on": counts[True][story], "loose_posts": counts[True].total()}
    return result
