"""Pick one list of parts per topic out of several proposals.

Usage: python3 pick.py <topics.json> <proposals.jsonl> > <topics with facets>
Most proposals must call the topic an EVENT. Among those, the list with the fewest broken names wins, the earliest on a tie.
A topic without a usable list is left out, which means it has no parts.
"""

import collections
import json
import re
import sys

# Names that stop being true, or say nothing, whatever the topic is. Kept short on purpose: the prompt is the main guard.
BROKEN = re.compile(r"khai mạc|bế mạc|tổng duyệt|bán kết|chung kết|tứ kết|vòng \d|vòng bảng|\btập \d|\bngày \d|trụ hạng|xuống hạng|vô địch"
                    r"|khủng hoảng|thông tin chung|tin chung|đánh giá|kỳ vọng|bên lề|phản ứng|diễn biến|bình luận|nhận định", re.IGNORECASE)
MIN_PARTS = 2


def broken(facets: list[dict]) -> int:
    """Return how many names of a list break the naming rules."""

    return sum(bool(BROKEN.search(facet["name"])) for facet in facets)


def choose(answers: list[dict]) -> list[dict]:
    """Return the parts to use, or an empty list when the topic has none."""

    events = [answer["facets"] for answer in answers if answer["kind"] == "EVENT" and len(answer["facets"]) >= MIN_PARTS]
    return min(events, key=broken) if len(events) * 2 > len(answers) else []


def main() -> None:
    """Print the topics that get parts, and a line per topic on stderr."""

    topics = {topic["key"]: topic for topic in json.load(open(sys.argv[1]))}
    answers = collections.defaultdict(list)
    for line in open(sys.argv[2]):
        row = json.loads(line)
        if "answer" in row:
            answers[row["key"].split("#")[0]].append(row["answer"])
    chosen = {key: choose(answers[key]) for key in topics}
    for key, facets in chosen.items():
        print(key, topics[key]["subject"], "|", [facet["name"] for facet in facets], "broken", broken(facets), file=sys.stderr)
    json.dump({"topics": [{**topics[key], "facets": facets} for key, facets in chosen.items() if facets]}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
