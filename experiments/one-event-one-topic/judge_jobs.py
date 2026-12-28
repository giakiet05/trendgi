"""Put the questions of the source tree, the identities and the jobs in one file for judge_run.py.

Usage, in apps/processor: uv run python ../../experiments/one-event-one-topic/judge_jobs.py <births_in.json> <ident7.json> > judge_in.json
"""

import json
import sys

from trend_processor.processing import cluster_judge, topic_inspector


def main() -> None:
    """Print the input of judge_run.py: old and new identities side by side, questions of the new wording."""

    data = json.load(open(sys.argv[1]))
    most = max(len(job["cand"]) for job in data["jobs"])
    json.dump({"jobs": data["jobs"], "anchors": data["anchors"], "runs": data["runs"], "ident": {"old": data["ident"], "new": json.load(open(sys.argv[2]))},
               "pair": topic_inspector.PAIR_QUESTION, "cluster": {n: cluster_judge.questions_for(n) for n in range(most + 1)}}, sys.stdout, ensure_ascii=False)


main()
