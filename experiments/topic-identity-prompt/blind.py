"""Print a grading sheet with the two prompts shuffled as A and B, and store the mapping separately.

Usage: python3 blind.py <work dir>
"""

import json
import pathlib
import random
import sys

work = pathlib.Path(sys.argv[1])
topics = {topic["id"]: topic for topic in json.loads((work / "set.json").read_text())["topics"]}
answers = {version: {(row := json.loads(line))["key"]: row.get("answer") for line in (work / f"ans-test-{version}-a.jsonl").open()}
           for version in ("old", "new")}
shuffle, mapping = random.Random(27), {}
for number, topic_id in enumerate(sorted(answers["old"], key=lambda i: (topics[i]["family"], topics[i]["born"])), 1):
    order = ["old", "new"]
    shuffle.shuffle(order)
    mapping[number] = {"id": topic_id, "A": order[0], "B": order[1]}
    print(f"#{number} {topics[topic_id]['family'][:4]}")
    for letter, version in zip("AB", order):
        answer = answers[version][topic_id]
        print(f"  {letter}: {answer['name']} | {answer['matter'][:185]}")
(work / "key.json").write_text(json.dumps(mapping))
