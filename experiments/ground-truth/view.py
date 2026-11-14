"""Print a range of annotation texts without query, cluster or stratum (blind view)."""

import json
import sys

LIMIT = 600


def main(path: str, first: int, last: int) -> None:
    """Print documents `first..last` of a texts.jsonl file, each capped at LIMIT characters."""

    for line in open(path, encoding="utf-8"):
        row = json.loads(line)
        if not first <= row["n"] <= last:
            continue
        title = " ".join((row.get("title") or "").split())
        text = " ".join((row.get("text") or "").split())
        body = (f"T: {title} | " if title else "") + text
        print(f"#{row['n']} [{row['source']}] {row.get('author') or '?'} {str(row.get('published_at'))[:10]}\n{body[:LIMIT]}\n")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))
