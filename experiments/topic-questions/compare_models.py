"""Separate what the change of model did from what the change of rule did, and try more variants of package B.

Written after the answers were seen, so nothing here decides a criterion.

Usage:
    python3 compare_models.py <answers dir>
"""

import argparse
import collections
import json

import common
import rules
import score

GROUPS = ("loose", "clean", "mixed_trend")


class DescribedBirths(score.JevAnswers):
    """Reads the birth question that also showed the written identity of the new topic."""

    def pair(self, case, kind="pair"):
        """Return the described answer wherever the plain birth question is asked for."""

        return super().pair(case, "birth_described" if kind == "birth_new" else kind)


def join_levels(cases, labels, answers):
    """Return `(case, truth, joined by Gemma and the old rule, by Jev and the old rule, by Jev and the new rule)`."""

    rows = []
    for case in cases["clusters"]:
        gemma, jev = score.Gemma().cluster(case), answers.cluster(case)
        rows.append((case, labels.truth(case), score.joins(rules.cluster_old(gemma, case["compared"]), case),
                     score.joins(rules.cluster_old(jev, case["compared"]), case),
                     score.joins(rules.cluster_new(jev, case["compared"], case["regrouped"]), case)))
    return rows


def compare(cases, labels, answers, described):
    """Build the report."""

    rows = join_levels(cases, labels, answers)
    prod = [row for row in rows if row[0]["series"] == common.PROD and row[0]["group"] in GROUPS]
    stories = collections.defaultdict(lambda: (set(), set(), set()))
    for case, truth, *joined in rows:
        if case["series"] == common.BENCHMARK and truth:
            for kept, runs in zip(joined, stories[labels.topics[case["topic_id"]]["name"]]):
                if kept:
                    runs.add(case["run"])
    pairs = collections.Counter()
    for case in cases["pairs"]:
        answer = answers.pair(case)
        pairs[f"{labels.pair(case['keep'], case['drop'])} -> {max(answer, key=answer.get)}"] += 1
    variants = {"call 6 only": (answers, {"ask_births": False}), "call 6 only, without same name": (answers, {"ask_births": False, "same_name": False}),
                "call 6 only, without watched": (answers, {"ask_births": False, "watched": False}),
                "births asked with a written identity": (described, {"ask_births": True})}
    return {"levels": ["gemma, old rule", "jev, old rule", "jev, new rule"],
            "prod_right_joined": [sum(row[level] for row in prod if row[1] is True) for level in (2, 3, 4)],
            "prod_wrong_joined_first_clustering": [sum(row[level] for row in prod if row[1] is False and not row[0]["regrouped"]) for level in (2, 3, 4)],
            "prod_right_joins_lost_in_whole_series_estimate": {
                "model": score.weigh([row[:4] for row in prod], cases["population"]),
                "model_and_rule": score.weigh([(*row[:3], row[4]) for row in prod], cases["population"])},
            "benchmark_runs_with_a_right_join": {story: [len(runs) for runs in levels] for story, levels in stories.items()},
            "pair_label_to_likeliest_answer": dict(pairs),
            "package_b": {title: {series: score.replay(series, cases, labels, source, rules.pair_new, **options) for series in (common.PROD, common.BENCHMARK)}
                          for title, (source, options) in variants.items()}}


def main():
    """Print the report."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("answers")
    folder = parser.parse_args().answers
    print(json.dumps(compare(common.read_json(common.HERE / "cases.json"), score.load_labels(), score.JevAnswers(folder), DescribedBirths(folder)),
                     ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
