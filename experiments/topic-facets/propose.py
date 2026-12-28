"""Print the chat jobs that propose parts. Usage: python3 propose.py <topics.json> <samples per topic> [model]"""

import json
import random
import sys

import prompt

SAMPLE = 80


def main() -> None:
    """Draw a different random sample for every repeat, so the answers show how much the parts depend on it."""

    topics = json.load(open(sys.argv[1]))
    jobs = []
    for topic in topics:
        for repeat in range(int(sys.argv[2])):
            posts = random.Random(f"{topic['key']}:{repeat}").sample(topic["posts"], min(SAMPLE, len(topic["posts"])))
            jobs.append(prompt.job(f"{topic['key']}#{repeat}", topic, [post["text"] for post in posts]))
    json.dump({"model": sys.argv[3] if len(sys.argv) > 3 else "deepseek/deepseek-v4.1-flash:free", "schema": prompt.SCHEMA, "jobs": jobs}, sys.stdout, ensure_ascii=False)


main()
