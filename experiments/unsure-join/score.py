"""Score the overlap rule for unsure cluster answers against the labels of `experiments/topic-questions`. No LLM call.

Usage:
    python3 score.py <folder of experiments/topic-questions> <answers dir>
"""

import argparse
import collections
import json
import pathlib
import sys

GROUPS = ("loose", "clean", "mixed_trend")


def decide_unsure(rules, matching, verdict, compared):
    """Decide a cluster with the rule under test.

    Args:
        rules: Module `rules` of the topic question test.
        matching: Module `trend_processor.processing.matching`.
        verdict: `ClusterVerdict`.
        compared: Stored rows of the compared topics.

    Returns:
        The decision of the rule in use, except that an unsure answer about the topic the posts point to joins it.
    """

    decision = rules.cluster_old(verdict, compared)
    if decision.action == matching.JOINED or verdict.one_story < rules.THRESHOLD:
        return decision
    match = matching.overlap_match([matching.Proposal(row["topic_id"], row["shared"], row["cluster_share"], row["topic_share"], row["similarity"])
                                    for row in compared], rules.MATCHING)
    if match and round(1 - verdict.same[match.topic_id], 6) < rules.THRESHOLD:
        return matching.Decision(matching.JOINED, match.topic_id, confirmed=True)
    return decision


def main():
    """Print the numbers behind the four criteria."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cases")
    parser.add_argument("answers")
    options = parser.parse_args()
    folder = pathlib.Path(options.cases).resolve()
    sys.path.insert(0, str(folder))
    import common
    import rules
    import score as base
    from trend_processor.processing import matching

    cases, labels, answers = common.read_json(folder / "cases.json"), base.load_labels(), base.JevAnswers(options.answers)
    prod, wrong, stories = collections.Counter(), collections.defaultdict(list), collections.defaultdict(lambda: ([set(), set(), set()]))
    for case in cases["clusters"]:
        verdict, truth = answers.cluster(case), labels.truth(case)
        kept = [base.joins(rules.cluster_old(base.Gemma().cluster(case), case["compared"]), case),
                base.joins(rules.cluster_old(verdict, case["compared"]), case),
                base.joins(decide_unsure(rules, matching, verdict, case["compared"]), case)]
        other = decide_unsure(rules, matching, verdict, case["compared"])
        if other.action == matching.JOINED and other != rules.cluster_old(verdict, case["compared"]):
            wrong[f"{case['series']} changed, right={truth}, same topic as stored={kept[2]}"].append(base.name(labels, case["topic_id"]))
        if case["series"] == common.PROD and case["group"] in GROUPS and truth is True:
            prod.update({name: value for name, value in zip(("gemma", "jev", "jev_unsure"), kept)})
        if case["series"] == common.BENCHMARK and truth:
            for level, value in zip(stories[labels.topics[case["topic_id"]]["name"]], kept):
                if value:
                    level.add(case["run"])
    births = []
    for case in cases["births"]:
        verdict = answers.cluster(case)
        decision = decide_unsure(rules, matching, verdict, case["compared"])
        if decision.action == matching.JOINED and decision != rules.cluster_old(verdict, case["compared"]):
            births.append([base.name(labels, decision.topic_id), base.name(labels, case["topic_id"]),
                           labels.pair(case["older"], case["topic_id"]) if decision.topic_id == case["older"] else "not the labelled pair"])
    print(json.dumps({"prod_right_joined": dict(prod), "benchmark_runs": {name: [len(level) for level in levels] for name, levels in stories.items()},
                      "changed": {name: dict(collections.Counter(rows)) for name, rows in wrong.items()}, "births_changed": births},
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
