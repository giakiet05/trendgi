"""Render answers for blind grading: posts first, then the three versions in a shuffled order without their effort.

Usage: python blind.py <work dir>. Reads `parts.json` and `out-parts-*.jsonl`; writes `blind.txt` and `blind-key.json`.
"""

import json
import pathlib
import random
import sys

EFFORTS = ("none", "low", "medium")


def main() -> None:
    """Write the sheet and the key that maps A, B and C back to efforts."""

    work, rng = pathlib.Path(sys.argv[1]), random.Random(20261228)
    answers = {effort: {row["key"]: row.get("summaries") or [] for row in map(json.loads, (work / f"out-parts-{effort}.jsonl").open())} for effort in EFFORTS}
    sheet, key, number = [], {}, 0
    for job in json.loads((work / "parts.json").read_text()):
        for index, part in enumerate(job["parts"]):
            number += 1
            order = rng.sample(EFFORTS, 3)
            key[str(number)] = {"key": job["key"], "part": part["name"], **dict(zip("ABC", order))}
            sheet += [f"\n### {number} {job['subject']} / {part['name']} / newest {job['latest_day']}"]
            sheet += [f"[{day[5:]}] {' '.join(text.split())}" for day, text in part["posts"]]
            for letter, effort in zip("ABC", order):
                row = answers[effort].get(job["key"], [])
                sheet.append(f"{letter}: {row[index] if index < len(row) else None}")
    (work / "blind.txt").write_text("\n".join(sheet))
    (work / "blind-key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1))


main()
