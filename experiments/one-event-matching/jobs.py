"""Write the clusters to judge, with the identity and merged names each topic had when its run started.

Usage: python3 jobs.py <births_in.json> <ident7.json> <pairs_out.jsonl> <bt.json> <rows.json> <wrong.json> > jobs.json

The first inputs are those of the merge-memory and one-event-one-topic trials; they hold post IDs of crawled data and stay
outside the repository.
"""

import collections
import json
import sys


def carried(pairs: list[dict], run: int) -> tuple[dict, dict]:
    """Replay the merges before a run.

    Returns:
        The topic whose identity each survivor carries (the wider one), and the topics each survivor took in.
    """

    who, taken = {}, collections.defaultdict(list)
    for pair in pairs:
        if pair["run"] >= run or pair["outcome"] != "MERGED":
            continue
        keep, drop, answer = pair["keep"], pair["drop"], pair["new"]
        first, second = who.get(keep, keep), who.get(drop, drop)
        taken[keep] += [first, second, *taken.pop(drop, [])]
        who[keep] = second if answer and answer["FIRST_IN_SECOND"] > max(answer["SECOND_IN_FIRST"], answer["SAME"]) else first
    return who, taken


def main() -> None:
    """Print the jobs."""

    births, names, backtest, rows, wrong = (json.load(open(sys.argv[n])) for n in (1, 2, 4, 5, 6))
    pairs = [json.loads(line) for line in open(sys.argv[3])]
    size = {topic["_id"]: topic.get("size") or 0 for topic in backtest["topics"]}
    compared = {f'{row["run"]}:{row["label"]}': row["compared"] for row in rows}
    jobs = []
    for job in births["jobs"]:
        who, taken = carried(pairs, job["run"])
        topics = []
        for candidate in job["cand"]:
            topic = candidate["id"]
            identity = who.get(topic, topic)
            seen, merged = set(), []
            for other in sorted(set(taken.get(topic, [])) - {identity}, key=lambda key: (-size.get(key, 0), key)):
                if names[other]["name"].casefold() not in seen:
                    seen.add(names[other]["name"].casefold())
                    merged.append(names[other]["name"])
            topics.append({"id": topic, "identity": identity, **{key: names[identity][key] for key in ("name", "subject", "matter")},
                           "merged": merged[:5], "anchors": births["anchors"].get(identity, [])})
        jobs.append({"key": job["key"], "kind": job["kind"], "run_id": births["runs"][job["run"]], "label": job["label"], "topic": job["topic"], "right": job["right"],
                     "topics": topics, "compared": compared[job["key"]]})
    json.dump(jobs + wrong, sys.stdout, ensure_ascii=False)


main()
