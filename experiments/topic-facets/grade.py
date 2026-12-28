"""Compare the sorter's answers with hand labels written before those answers were opened.

Usage: python3 grade.py <grade_ids.json> <sorted.jsonl> <labels.txt>
A label is `number:first/second/...`: the first value is the reader's own pick, the others are facets the reader also accepts.
"""
import collections
import json
import sys


def short(answer):
    """Turn a sorter answer into the letter used in the label file."""
    return {"OTHER": "O", "OFF_TOPIC": "X"}.get(answer, answer.removeprefix("PART_"))


def main():
    """Print accuracy per topic, strict and lenient, then every post the sorter got wrong."""
    ids = json.load(open(sys.argv[1]))
    rows = collections.defaultdict(dict)
    for line in open(sys.argv[2]):
        answer = json.loads(line)
        rows[answer["key"]].update(answer.get("rows", {}))
    labels = {int(k): v.split("/") for k, v in (item.split(":") for item in open(sys.argv[3]).read().split())}
    score = collections.defaultdict(collections.Counter)
    for number, item in enumerate(ids, 1):
        found = rows[item["key"]].get(item["id"])
        got = short(found[0]) if found else "missing"
        count = score[item["key"]]
        count["posts"] += 1
        count["strict"] += got == labels[number][0]
        count["lenient"] += got in labels[number]
        if got != labels[number][0]:
            kind = "alternate" if got in labels[number] else "WRONG"
            print(number, item["key"], "label", "/".join(labels[number]), "got", got, round(found[1], 2) if found else "", kind)
    score["all"] = sum(score.values(), collections.Counter())
    for key, count in score.items():
        print(key, dict(count))


if __name__ == "__main__":
    main()
