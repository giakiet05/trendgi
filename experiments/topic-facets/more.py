"""Second pass over posts sorted under OTHER, for topics where OTHER passes a share of the on-topic posts.

Usage: python3 more.py jobs <sort_input.json> <sorted.jsonl> [model]                      prints jobs that ask for extra parts
       python3 more.py sort <sort_input.json> <sorted.jsonl> <proposals.jsonl>    prints the OTHER posts to sort again, with all parts
"""

import collections
import json
import random
import sys

import prompt

LIMIT, MOST_PARTS, SAMPLE = 0.2, 8, 80


def leftovers(topics: list[dict], sorted_path: str) -> dict[str, list[dict]]:
    """Return the OTHER posts of every topic that has too many of them."""

    rows = collections.defaultdict(dict)
    for line in open(sorted_path):
        answer = json.loads(line)
        rows[answer["key"]].update(answer.get("rows", {}))
    found = {}
    for topic in topics:
        part = {post: answer[0] for post, answer in rows[topic["key"]].items()}
        inside = sum(value != "OFF_TOPIC" for value in part.values())
        rest = [post for post in topic["posts"] if part.get(post["id"]) == "OTHER"]
        if len(rest) > LIMIT * inside:
            found[topic["key"]] = rest
    return found


def main() -> None:
    """Print the input of the next step."""

    topics = json.load(open(sys.argv[2]))["topics"]
    rest = leftovers(topics, sys.argv[3])
    picked = [topic for topic in topics if topic["key"] in rest]
    if sys.argv[1] == "jobs":
        jobs = [prompt.job(f"{topic['key']}#0", topic, [post["text"] for post in random.Random(topic["key"]).sample(rest[topic["key"]], min(SAMPLE, len(rest[topic["key"]])))],
                           topic["facets"], MOST_PARTS - len(topic["facets"])) for topic in picked]
        json.dump({"model": sys.argv[4] if len(sys.argv) > 4 else "deepseek/deepseek-v4.1-flash:free", "schema": prompt.SCHEMA, "jobs": jobs}, sys.stdout, ensure_ascii=False)
        return
    extra = {row["key"].split("#")[0]: row["answer"]["facets"] for row in map(json.loads, open(sys.argv[4])) if "answer" in row}
    json.dump({"topics": [{**topic, "facets": topic["facets"] + extra[topic["key"]], "posts": rest[topic["key"]]}
                          for topic in picked if extra.get(topic["key"])]}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
