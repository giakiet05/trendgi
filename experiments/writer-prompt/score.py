"""Make the blind grading sheets, then turn the grades into the result.

Usage:
    python3 score.py sheet  <set.json> <answers dir> <sheets dir>    # holds post text: keep outside the repository
    python3 score.py report <set.json> <answers dir> <results dir>   # reads grades.json next to this file
"""

import json
import pathlib
import random
import re
import sys

from run_writer import DRAWS, VERSIONS, answer_path

LETTERS = "ABCD"
MISSED_LIMIT, TOO_FEW, BROAD_MARGIN = 3, 2, 2
FLAGS = ("subject_wrong", "matter_wrong", "subject_extra", "one_step", "broad", "matter_one_step")
REQUIRED = {"subject", "matter", "name", "domain", "summary", "search_queries", "new_events", "entities", "selected_posts",
            "marketing", "social_management"}
# Same rule as `topic_writer.clean_name`, which the pipeline applies to every name.
NAME_FILLER = re.compile(r"^vụ(?:\s+án|\s+việc)?\s+(?!mùa\b)", re.IGNORECASE)


def written(record):
    """Return the identity fields of one stored answer, or None when its JSON is broken or incomplete."""

    try:
        parsed = json.loads(record["response"]["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict) or not REQUIRED <= parsed.keys() or not all(parsed[key] for key in ("subject", "matter", "name")):
        return None
    identity = {key: " ".join(parsed[key].split()) for key in ("subject", "matter", "name", "domain")}
    rest = NAME_FILLER.sub("", identity["name"])
    identity["name"] = rest[:1].upper() + rest[1:] if rest else identity["name"]
    return identity


def order(topic_id):
    """Return `{letter: (version, draw)}` of one topic, shuffled by a seed that depends only on the topic."""

    variants = [(version, draw) for version in VERSIONS for draw in DRAWS]
    random.Random(f"blind:{topic_id}").shuffle(variants)
    return dict(zip(LETTERS, variants, strict=True))


def narrow(grade):
    """Tell whether a name is narrower than its story."""

    return bool(grade["one_step"]) or len(grade["missed"]) >= MISSED_LIMIT


def tally(rows):
    """Count what the README asks for over the graded answers of one prompt.

    Args:
        rows: Grades; None stands for an answer that could not be read.
    """

    graded = [row for row in rows if row is not None]
    return {"answers": len(rows), "unreadable": len(rows) - len(graded), "narrow": sum(narrow(row) for row in graded),
            **{flag: sum(bool(row[flag]) for row in graded) for flag in FLAGS}}


def verdict(old, new):
    """Apply the criteria of the README to the tallies of the unseen topics, first draw."""

    subjects = new["subject_wrong"] == 0 and new["unreadable"] == 0
    names = "inconclusive" if old["narrow"] <= TOO_FEW else "pass" if new["narrow"] * 2 <= old["narrow"] else "fail"
    return {"subjects": "pass" if subjects else "fail", "names": names, "too_broad": new["broad"] - old["broad"] >= BROAD_MARGIN}


def load(set_path, answers):
    """Return the exported set and `{topic_id: {(version, draw): identity or None}}`."""

    data = json.loads(pathlib.Path(set_path).read_text())
    return data, {case["id"]: {(version, draw): written(json.loads(answer_path(answers, case["id"], version, draw).read_text()))
                               for version in VERSIONS for draw in DRAWS} for case in data["topics"]}


def sheet(set_path, answers, out):
    """Write one grading sheet per topic: the input, then the four answers under neutral letters."""

    data, identities = load(set_path, answers)
    folder = pathlib.Path(out)
    folder.mkdir(parents=True, exist_ok=True)
    for number, case in enumerate(data["topics"], start=1):
        lines = [f"TOPIC {case['id']}", case["input"].split("\nTop comments:")[0], ""]
        for letter, variant in order(case["id"]).items():
            identity = identities[case["id"]][variant]
            lines += [f"{letter}. UNREADABLE"] if identity is None else [
                f"{letter}. name:    {identity['name']}", f"   subject: {identity['subject']}", f"   matter:  {identity['matter']}"]
        (folder / f"{number:02}.txt").write_text("\n".join(lines) + "\n")


def report(set_path, answers, out):
    """Open the blind order, count, and store the numbers with every written identity."""

    data, identities = load(set_path, answers)
    grades = json.loads((pathlib.Path(__file__).parent / "grades.json").read_text())
    rows = {case["id"]: {variant: grades[case["id"]][letter] if identities[case["id"]][variant] else None
                         for letter, variant in order(case["id"]).items()} for case in data["topics"]}
    result = {"tallies": {f"{group}, draw {draw}, {version}": tally([rows[case["id"]][version, draw] for case in data["topics"]
                                                                   if case["group"] == group])
                          for group in ("unseen", "seen") for draw in DRAWS for version in VERSIONS}}
    result["verdict"] = verdict(result["tallies"]["unseen, draw 1, old"], result["tallies"]["unseen, draw 1, new"])
    result["topics"] = [{"id": case["id"], "group": case["group"], "gemma": case["gemma"], "answers": [
        {"prompt": version, "draw": draw, **(identities[case["id"]][version, draw] or {}),
         "narrow": narrow(grade) if grade else None, "grade": grade}
        for version in VERSIONS for draw in DRAWS for grade in [rows[case["id"]][version, draw]]]} for case in data["topics"]]
    target = pathlib.Path(out) / "report.json"
    target.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({"tallies": result["tallies"], "verdict": result["verdict"]}, indent=1))


if __name__ == "__main__":
    {"sheet": sheet, "report": report}[sys.argv[1]](*sys.argv[2:5])
