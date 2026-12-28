"""Score the answers of trial.py find against the approved events. Usage: python3 score.py <series> <find.jsonl> [min probability]"""

import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

DOCUMENT = json.load(open(Path(__file__).parents[1] / "ground-truth/sets/benchmark-prod-v1/events.json"))


def main() -> None:
    """Print how many duplicates were suggested and merged, and every merge the key does not confirm."""

    series, path, least = sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.7
    event_of = {topic: key for key, event in DOCUMENT["events"].items() for topic in ((event.get("topics") or {}).get(series) or [])}
    forbidden = {frozenset(pair) for group in DOCUMENT["must_not_merge"] for pair in combinations(group["events"], 2)}
    count, wrong, missed = Counter(), [], []
    for line in open(path):
        run = json.loads(line)
        if "run" not in run:
            print(run)
            continue
        merged, suggested = {}, {}
        for pair in run["pairs"]:
            answer = pair["answer"]
            yes = pair["identical"] or sum(value for key, value in answer.items() if key != "DIFFERENT") >= least
            a, b, best = pair["a"], pair["b"], max((v, k) for k, v in answer.items())
            for left, right in ((a, b), (b, a)):
                suggested.setdefault(left, set()).add(right)
                if yes:
                    merged.setdefault(left, set()).add(right)
            count["pairs asked"] += 1
            events = event_of.get(a), event_of.get(b)
            if yes and (None in events or events[0] != events[1]):
                count["merges across events"] += 1
                count["forbidden pairs merged"] += frozenset(events) in forbidden
                wrong.append((run["run"], frozenset(events) in forbidden, events, pair["names"], best))
        seen = Counter(event_of.get(topic) for topic in run["names"] if topic not in run["new"])
        for topic in run["names"]:
            event = event_of.get(topic)
            if topic not in run["new"] or not event:
                continue
            twins = {other for other in run["names"] if other != topic and event_of.get(other) == event}
            if seen[event]:
                count["duplicates"] += 1
                count["suggested"] += bool(twins & suggested.get(topic, set()))
                count["merged"] += bool(twins & merged.get(topic, set()))
                if not twins & merged.get(topic, set()):
                    missed.append((run["run"], event, run["names"][topic], [run["names"][t] for t in twins], bool(twins & suggested.get(topic, set()))))
            seen[event] += 1
    print(dict(count))
    print("MISSED", *missed, sep="\n  ")
    print("ACROSS", *wrong, sep="\n  ")


main()
