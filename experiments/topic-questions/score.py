"""Score the answers against the hand labels and the criteria of `README.md`. Prints one JSON report without post text.

Usage:
    python3 score.py <answers dir>     answers written by run_jev.py
    python3 score.py --oracle          perfect answers built from the labels: the best the rules could reach
"""

import argparse
import collections
import json
import pathlib

import common
import rules
from trend_processor.processing.matching import JOINED
from trend_processor.processing.review_rules import DIFFERENT, KEPT, MERGED

STORIES = ("ONE_STORY", "NAMED_OCCASION")


class JevAnswers:
    """Reads the stored answers. Every method returns None for a question that was not answered completely."""

    def __init__(self, folder):
        """Load the index `run_jev.py` wrote; answers are read when asked for."""

        self._folder, self._index = pathlib.Path(folder), common.read_json(pathlib.Path(folder) / "index.json")

    def _found(self, kind, case):
        """Return the `answers` part of one response, or an empty dict."""

        path = self._folder / f"{self._index[kind][case['id']]}.json"
        return (common.read_json(path).get("answers") or {}) if path.exists() else {}

    def _choice(self, found, name, values):
        """Return the probabilities of one choice question, or None when any is missing."""

        given = (found.get(name) or {}).get("probabilities") or {}
        return {value: given[value] for value in values} if all(isinstance(given.get(value), (int, float)) for value in values) else None

    def pair(self, case, kind="pair"):
        """Return the probability of `SAME`, `PART` and `DIFFERENT`."""

        return self._choice(self._found(kind, case), "pair", ("SAME", "PART", "DIFFERENT"))

    def cluster(self, case):
        """Return the `ClusterVerdict` of call 1."""

        found, ids = self._found("cluster", case), [row["topic_id"] for row in case["compared"]]
        answers = {"kind": self._choice(found, "kind", STORIES), "advertising": self._choice(found, "advertising", ("ADVERTISING",)),
                   **{f"same_{number}": self._choice(found, f"same_{number}", ("SAME",)) for number in range(1, len(ids) + 1)}}
        return rules.verdict_of(answers, ids) if all(answers.values()) else None

    def matter_old(self, case):
        """Return the probabilities of the question in use."""

        return self._choice(self._found("matter_old", case), "matter", ("MORE_THAN_HALF", "THIRD_TO_HALF", "UNDER_THIRD"))

    def matter_new(self, case):
        """Return one probability per post."""

        found = self._found("matter_new", case)
        given = [(found.get(f"post_{number}") or {}).get("noul") for number in range(1, len(case["posts"]) + 1)]
        return given if all(isinstance(value, (int, float)) for value in given) else None


class Labels:
    """The hand labels of this folder and the story labels of the benchmark."""

    def __init__(self, topics, posts, pairs, benchmark):
        """Index the label files."""

        self.topics = {topic["id"]: topic for topic in topics}
        self._marks = {topic_id: {document: mark for name, mark in (("yes", True), ("no", False), ("unclear", None)) for document in groups[name]}
                       for topic_id, groups in posts.items()}
        self._pairs = {frozenset((row["older"], row["newer"])): row["label"] for row in pairs["pairs"]}
        self.duplicates, self._benchmark = [row["topics"] for row in pairs["duplicates"]], benchmark

    def pair(self, first, second):
        """Return `SAME`, `PART`, `DIFFERENT`, or None for an unclear pair."""

        return self._pairs[frozenset((first, second))]

    def posts(self, case):
        """Return one mark per post of a case, or None when its posts were not labelled for this topic."""

        topic_id = case["topic_id"]
        if case["series"] == common.BENCHMARK:
            story = self._benchmark["topics"].get(topic_id)
            return story and [None if (given := self._benchmark["posts"].get(document)) is None else given == story for document in case["posts"]]
        marks = self._marks.get(topic_id, {})
        return [marks[document] for document in case["posts"]] if marks.keys() >= set(case["posts"]) else None

    def truth(self, case):
        """Return whether most posts of a case are about its topic; None when unclear or unlabelled."""

        marks = self.posts(case)
        return rules.truth_of(marks) if marks else None


class Oracle:
    """Answers every question as the labels do."""

    def __init__(self, labels):
        """Keep the labels."""

        self._labels = labels

    def pair(self, case, kind="pair"):
        """Return certainty for the label of the two topics; an unclear pair has no answer."""

        ids = (case["older"], case["topic_id"]) if "older" in case else (case["keep"], case["drop"])
        label = self._labels.pair(*ids)
        return label and {value: float(value == label) for value in ("SAME", "PART", "DIFFERENT")}

    def cluster(self, case):
        """Return the stored verdict of Gemma with the kind replaced by the label where there is one.

        The rule under test only reads the kind anew, so the answers about topics stay as they were.
        """

        truth, same = self._labels.truth(case), {row["topic_id"]: row["same"] for row in case["compared"]}
        return rules.ClusterVerdict(case["gemma_one_story"] if truth is None else float(truth), case["gemma_advertising"], same)

    def _marks(self, case):
        """Return the marks with unclear posts read as not about the topic."""

        return [float(mark is True) for mark in self._labels.posts(case) or [None] * len(case["posts"])]

    def matter_old(self, case):
        """Return certainty for the right one of the three choices."""

        outcome = rules.matter_new(self._marks(case))[0]
        return {"MORE_THAN_HALF": float(outcome == KEPT), "THIRD_TO_HALF": 0.0, "UNDER_THIRD": float(outcome == rules.REMOVED)}

    def matter_new(self, case):
        """Return one certainty per post."""

        return self._marks(case)


class Gemma:
    """The verdicts on clusters that the pipeline stored. It has no answer to the new questions."""

    def cluster(self, case):
        """Return the stored verdict."""

        return rules.ClusterVerdict(case["gemma_one_story"], case["gemma_advertising"], {row["topic_id"]: row["same"] for row in case["compared"]})


def share_of(part, whole):
    """Return a rounded share, or None without a whole."""

    return round(part / whole, 4) if whole else None


def left_over(duplicates, gone):
    """Count the topics a reader still sees twice.

    Args:
        duplicates: Lists of topics that are one story.
        gone: Topics that no longer exist.
    """

    return sum(max(0, sum(topic_id not in gone for topic_id in group) - 1) for group in duplicates)


def replay(series, cases, labels, answers, rule, *, ask_births, **options):
    """Run package B over one stored series.

    Args:
        series: Series name.
        cases: Content of `cases.json`.
        labels: `Labels`.
        answers: `JevAnswers` or `Oracle`.
        rule: `rules.pair_old` or `rules.pair_new`.
        ask_births: Also ask before a topic is created.
        options: Passed on to `rules.replay_pairs`.

    Returns:
        Dict with the topics left twice, the merges by label, and how many questions each run asked.
    """

    rows = [row for row in cases["pairs"] if row["series"] == series]
    births = [row for row in cases["births"] if row["series"] == series and row["asked"]] if ask_births else []
    joined = [row for row in births if (answer := answers.pair(row, "birth_new")) and rule(answer, row["shared"]) == MERGED]
    known = {row["id"]: answer for row in rows if (answer := answers.pair(row))}
    asked, merges = rules.replay_pairs(rows, known, rule, gone={row["topic_id"] for row in joined}, **options)
    pairs = [("birth", row["older"], row["topic_id"]) for row in joined] + [("pair", row["keep"], row["drop"]) for row in merges]
    merged = collections.defaultdict(list)
    for how, older, newer in pairs:
        merged[labels.pair(older, newer) or "UNCLEAR"].append(f"{how}: {name(labels, older)} <- {name(labels, newer)}")
    gone = {newer for _, _, newer in pairs} | {topic_id for topic_id, topic in labels.topics.items() if topic["removed"]}
    runs = collections.Counter(int(case.split(":")[1]) for case in asked) + collections.Counter(row["run"] for row in births)
    return {"left_over": left_over(labels.duplicates, gone) if series == common.PROD else None, "merged": dict(merged),
            "asked": len(asked) + len(births), "asked_births": len(births), "asked_unanswered": sum(case not in known for case in asked),
            "runs": len(runs), "asked_per_run_max": max(runs.values(), default=0)}


def name(labels, topic_id):
    """Return a topic's name with the start of its ID, because several topics share a name."""

    return f"{labels.topics[topic_id]['name']} ({topic_id[:6]})"


def score_pairs(cases, labels, answers):
    """Score package B: both series with the old rule, the new rule, and the new rule without each of its parts."""

    def same_only(answer, shared):
        """The new rule without the sentence about a part with many common posts."""

        return rules.pair_new(answer, 0.0)

    full = {"rule": rules.pair_new, "ask_births": True}
    variants = {"old": {"rule": rules.pair_old, "ask_births": False, "watched": False, "same_name": False}, "new": full,
                "new_without_watched": {**full, "watched": False}, "new_without_same_name": {**full, "same_name": False},
                "new_without_part_rule": {**full, "rule": same_only}, "new_without_births": {**full, "ask_births": False},
                "new_counting_cluster_posts_only": {**full, "shared_key": "shared_cluster"}}
    report = {series: {title: replay(series, cases, labels, answers, **options) for title, options in variants.items()}
              for series in (common.PROD, common.BENCHMARK)}
    new = [report[series]["new"] for series in report]
    wrong = [entry for run in new for entry in run["merged"].get(DIFFERENT, ())]
    left = report[common.PROD]["new"]["left_over"]
    report["births"] = score_births(cases, labels, answers)
    report["criteria"] = {"1_left_over_at_most_5": [left, left <= 5], "2_no_different_pair_merged": [wrong, not wrong]}
    return report


def score_births(cases, labels, answers):
    """Compare, birth by birth, what the old question, the new one, and the new one with a written identity decide."""

    rows = []
    for case in cases["births"]:
        verdict = answers.cluster(case)
        old = verdict and rules.cluster_old(verdict, case["compared"])
        new, described = answers.pair(case, "birth_new"), answers.pair(case, "birth_described")
        rows.append({"id": case["id"], "older": name(labels, case["older"]), "newer": name(labels, case["topic_id"]), "asked": case["asked"],
                     "label": labels.pair(case["older"], case["topic_id"]), "old_joins": bool(old and old.action == JOINED and old.topic_id == case["older"]),
                     "new": new and rules.pair_new(new, case["shared"]), "new_described": described and rules.pair_new(described, case["shared"])})
    return rows


def joins(decision, case):
    """Tell whether a cluster still joins the topic it joined in the stored series."""

    return decision.action == JOINED and decision.topic_id == case["topic_id"]


def weigh(rows, population):
    """Estimate, for all joined clusters of the production series, which part of the right ones the new rule loses.

    The set holds every joined cluster that was not one story but only some of the others, so each of the others stands
    for several.

    Args:
        rows: `(case, truth, joined under the old rule, joined under the new rule)`.
        population: How many one-story clusters joined in each clustering of the whole series.
    """

    total = {row["regrouped"]: row["one_story"] for row in population}
    chosen = collections.Counter(case["regrouped"] for case, *_ in rows if case["group"] != "loose")
    old = lost = 0.0
    for case, truth, before, after in rows:
        if truth and before:
            weight = 1.0 if case["group"] == "loose" else total[case["regrouped"]] / chosen[case["regrouped"]]
            old, lost = old + weight, lost + weight * (not after)
    return share_of(lost, old)


def score_clusters(cases, labels, answers):
    """Score the first half of package C: the clusters call 1 lets into a topic, under the old and the new rule."""

    rows, unanswered = [], 0
    for case in cases["clusters"]:
        verdict = answers.cluster(case)
        if verdict is None:
            unanswered += 1
            continue
        rows.append((case, labels.truth(case), joins(rules.cluster_old(verdict, case["compared"]), case),
                     joins(rules.cluster_new(verdict, case["compared"], case["regrouped"]), case)))
    prod = [row for row in rows if row[0]["series"] == common.PROD and row[0]["group"] != "trend_peak"]
    wrong = {rule: sum(row[index] and row[1] is False and not row[0]["regrouped"] for row in prod) for rule, index in (("old", 2), ("new", 3))}
    right = {rule: sum(row[index] and row[1] is True for row in prod) for rule, index in (("old", 2), ("new", 3))}
    stories, topics = collections.defaultdict(lambda: (set(), set())), {}
    for case, truth, old, new in rows:
        if case["series"] == common.BENCHMARK and truth:
            topics[case["topic_id"]] = labels.topics[case["topic_id"]]["name"]
            for kept, runs in zip((old, new), stories[case["topic_id"]]):
                if kept:
                    runs.add(case["run"])
    lost = {topics[topic_id]: [len(old - new), len(old)] for topic_id, (old, new) in stories.items()}
    broken = {title: counts for title, counts in lost.items() if counts[0] > max(1, 0.1 * counts[1])}
    return {"unanswered": unanswered, "unclear": sum(row[1] is None for row in prod), "wrong_joined_first_clustering": wrong, "right_joined": right,
            "right_joins_lost_in_whole_series_estimate": weigh(prod, cases["population"]),
            "benchmark_runs_lost_of": lost, "criteria": {
                "1_wrong_joins_halved": [wrong, wrong["new"] <= wrong["old"] / 2],
                "2_right_joins_lost_at_most_5_percent": [share_of(right["old"] - right["new"], right["old"]), right["old"] - right["new"] <= 0.05 * right["old"]],
                "3_no_story_loses_over_10_percent_of_runs": [broken, not broken]}}


def score_matter(cases, labels, answers):
    """Score the second half of package C: the topics call 5 clears, with the old and the new question.

    `gemma_old` is what the stored series decided. It read the loose posts too, so it only roughly separates the model
    from the question.
    """

    rows, posts, unanswered = [], collections.Counter(), 0
    for case in cases["topics"]:
        marks = labels.posts(case)
        old, new = answers.matter_old(case), answers.matter_new(case)
        if not marks:
            continue
        if old is None or new is None:
            unanswered += 1
            continue
        posts.update((mark, value >= rules.POST_THRESHOLD) for mark, value in zip(marks, new) if mark is not None)
        rows.append((case["series"], rules.truth_of(marks), rules.matter_old(old) == KEPT, rules.matter_new(new)[0] == KEPT, case["gemma_outcome"] == KEPT))

    def counts(chosen):
        """Count the mistakes of both questions among some rows."""

        true, false = [row for row in chosen if row[1] is True], [row for row in chosen if row[1] is False]
        return {"true": len(true), "false": len(false), "unclear": len(chosen) - len(true) - len(false),
                "cleared_wrongly": {"old": sum(row[2] for row in false), "new": sum(row[3] for row in false)},
                "missed": {"old": sum(not row[2] for row in true), "new": sum(not row[3] for row in true)},
                "gemma_old": {"cleared_wrongly": sum(row[4] for row in false), "missed": sum(not row[4] for row in true)}}

    every = counts(rows)
    wrong, missed = every["cleared_wrongly"], every["missed"]
    return {"unanswered": unanswered, "all": every, **{series: counts([row for row in rows if row[0] == series]) for series in (common.PROD, common.BENCHMARK)},
            "posts": {"right_yes": posts[True, True], "wrong_no": posts[True, False], "wrong_yes": posts[False, True], "right_no": posts[False, False]},
            "criteria": {"1_wrongly_cleared_halved": [wrong, wrong["new"] <= (wrong["old"] / 2 if wrong["old"] >= 4 else wrong["old"])],
                         "2_missed_grows_at_most_5_percent": [missed, missed["new"] - missed["old"] <= 0.05 * every["true"]]}}


def score_trends(cases, labels, answers):
    """Count the trends read by hand that package C would stop.

    A trend is stopped when the new call 5 does not clear its topic in the run it opened, or when none of the clusters
    that carried it in its busiest run would still join while the old rule lets at least one in. A run in which a cluster
    started the topic cannot be stopped the second way, and an unanswered question never counts as a stop.
    """

    topics = {(case["topic_id"], case["run"]): case for case in cases["topics"] if case["series"] == common.PROD}
    clusters, blocked, total = {case["id"]: case for case in cases["clusters"]}, collections.defaultdict(list), collections.Counter()
    for trend in cases["trends"]:
        total[trend["verdict"]] += 1
        opened = topics.get((trend["topic_id"], trend["opened_run"]))
        found = opened and answers.matter_new(opened)
        reasons = ["opening"] if found and rules.matter_new(found)[0] != KEPT else []
        verdicts = [(clusters[cluster_id], answers.cluster(clusters[cluster_id])) for cluster_id in trend["clusters"]]
        if not trend["created"] and all(verdict for _, verdict in verdicts):
            before = any(joins(rules.cluster_old(verdict, case["compared"]), case) for case, verdict in verdicts)
            after = any(joins(rules.cluster_new(verdict, case["compared"], case["regrouped"]), case) for case, verdict in verdicts)
            if before and not after:
                reasons.append("busiest run")
        if reasons:
            blocked[trend["verdict"]].append([name(labels, trend["topic_id"]), reasons])
    mixed, clean = len(blocked["mixed"]), len(blocked["clean"])
    return {"trends": dict(total), "blocked": dict(blocked), "criteria": {"at_least_3_mixed_blocked": [mixed, mixed >= 3],
                                                                         "at_most_1_clean_blocked": [clean, clean <= 1]}}


def report_of(cases, labels, answers):
    """Return the whole report for one source of answers."""

    return {"B": score_pairs(cases, labels, answers), "C1": score_clusters(cases, labels, answers),
            "C1_gemma": score_clusters(cases, labels, Gemma()), "C5": score_matter(cases, labels, answers), "C": score_trends(cases, labels, answers)}


def load_labels():
    """Read every label file of this folder."""

    folder = common.HERE / "labels"
    return Labels(common.read_json(common.HERE / "topics.json")["topics"], *(common.read_json(folder / f"{name}.json") for name in ("posts", "pairs", "benchmark")))


def main():
    """Print the report."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("answers", nargs="?")
    source.add_argument("--oracle", action="store_true")
    options = parser.parse_args()
    labels = load_labels()
    answers = Oracle(labels) if options.oracle else JevAnswers(options.answers)
    print(json.dumps(report_of(common.read_json(common.HERE / "cases.json"), labels, answers), ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
