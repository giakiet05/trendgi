"""Find names whose year is neither in the posts nor the year of the latest post.

Usage: python3 years.py <set.json> <answers.jsonl> [...]
"""

import json
import re
import sys


def main() -> None:
    """Print every name, subject or matter with a year the input does not support."""

    inputs = {topic["id"]: topic["input"] for topic in json.load(open(sys.argv[1]))["topics"]}
    for path in sys.argv[2:]:
        rows = [json.loads(line) for line in open(path)]
        wrong = []
        for row in rows:
            answer = row.get("answer") or {}
            text = " ".join(answer.get(field, "") for field in ("name", "subject", "matter"))
            missing = [year for year in set(re.findall(r"(?<!\d)20\d\d(?!\d)", text)) if year not in inputs[row["key"]]]
            if missing:
                wrong.append((row["key"][:6], answer["name"], missing))
        print(path.rsplit("/", 1)[-1], f"{len(wrong)}/{len(rows)}", wrong)


main()
