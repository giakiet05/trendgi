"""Decide every judged cluster with the rules of the source tree and count the outcomes. No LLM call.

Usage, with apps/processor/src on PYTHONPATH: python3 score.py <jobs.json> <answers.jsonl> [--rows]
"""

import collections
import json
import sys

from trend_processor.processing import matching
from trend_processor.worker.schemas import MatchingParameters


def decide(job: dict, answer: dict, params: MatchingParameters) -> matching.Decision:
    """Apply the shipped rule to one answer."""

    proposals = [matching.Proposal(row["topic_id"], row["shared"], row["cluster_share"], row["topic_share"], row["similarity"]) for row in job["compared"]]
    return matching.decide_with_llm(matching.ClusterVerdict(answer["one"], answer["ad"], answer["same"]), proposals, "NEW", params)


def main() -> None:
    """Print the table with and without the soft lock, then the joins to read by hand."""

    jobs = {job["key"]: job for job in json.load(open(sys.argv[1]))}
    answers = [json.loads(line) for line in open(sys.argv[2])]
    print("calls", len(answers), "input tokens", sum(row["tokens"] for row in answers), "refused", sum("refused" in row for row in answers))
    for name, params in (("off", MatchingParameters(sticky_min_cluster_share=1.0)), ("on", MatchingParameters())):
        table = collections.Counter()
        for answer in answers:
            job, decision = jobs[answer["key"]], decide(jobs[answer["key"]], answer, params)
            outcome = decision.action if decision.action != matching.JOINED else "right" if decision.topic_id in job["right"] else "elsewhere"
            table[job["kind"], outcome + ("+lock" if decision.reason == matching.STICKY else "")] += 1
        print("soft lock", name)
        for (kind, outcome), count in sorted(table.items()):
            print(f"  {kind:8} {outcome:16} {count}")
    if "--rows" in sys.argv:
        for answer in answers:
            job, decision = jobs[answer["key"]], decide(jobs[answer["key"]], answer, MatchingParameters())
            names = {topic["id"]: topic["name"] for topic in job["topics"]}
            if job["kind"] == "old" or (job["kind"] in ("dup", "joined") and decision.topic_id not in job["right"]) or (job["kind"] in ("alone", "dropped") and decision.action == matching.JOINED):
                print(json.dumps({"key": job["key"], "kind": job["kind"], "was": job.get("name"), "topic": job["topic"], "now": decision.action, "to": names.get(decision.topic_id), "why": decision.reason,
                                  "one": round(answer["one"], 2), "same": {names[key]: round(value, 2) for key, value in answer["same"].items()},
                                  "right": [names[key] for key in job["right"]]}, ensure_ascii=False))


main()
