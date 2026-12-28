"""Print the clusters where the shipped soft lock, on stored answers, joins a topic not labelled right.

Usage: python3 old_cases.py <answers dir of experiments/topic-questions> > wrong.json
"""

import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "topic-questions"))
import common  # noqa: E402
import score  # noqa: E402

from trend_processor.processing import matching  # noqa: E402


def main() -> None:
    """Print them in the shape of jobs.json, with the identities the topics had then."""

    cases, labels, answers = common.read_json(common.HERE / "cases.json"), score.load_labels(), score.JevAnswers(sys.argv[1])
    topics = {row["id"]: row for row in common.read_json(common.HERE / "topics.json")["topics"]}
    jobs = []
    for case in cases["clusters"]:
        proposals = [matching.Proposal(row["topic_id"], row["shared"], row["cluster_share"], row["topic_share"], row["similarity"]) for row in case["compared"]]
        decision = matching.decide_with_llm(answers.cluster(case), proposals, "NEW", matching.MatchingParameters())
        if decision.reason != matching.STICKY or labels.truth(case) is True:
            continue
        shown = [topics[row["topic_id"]] for row in case["compared"]]
        jobs.append({"key": case["id"], "kind": "old", "name": f"{topics[case['topic_id']]['name']}, labelled {labels.truth(case)}", "topic": case["topic_id"], "right": [],
                     "size": case["size"], "sample": case["posts"], "compared": case["compared"],
                     "topics": [{"id": row["id"], "identity": row["id"], "name": row["name"], "subject": row["subject"] or row["name"], "matter": row["matter"], "merged": [], "anchors": row["anchors"]}
                                for row in shown]})
    json.dump(jobs, sys.stdout, ensure_ascii=False)


main()
