"""Check the four criteria of README.md on the output of export_activity.py and write results/.

Usage: python3 compare.py /tmp/activity.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from statistics import mean, median

from ranking import (
    MIN_ENGAGEMENT_POSTS,
    Topic,
    new_order,
    old_order,
    without_engagement,
)

RESULTS = Path(__file__).with_name("results")
SHOWN_RUNS = (7, 14, 21, 28)
MAX_SHIFT = 2
TOP = 10


def topic_of(row: dict) -> Topic:
    """Build the ranking input from an exported topic."""

    return Topic(row["id"], row["posts"], row["channels"], len(row["sources"]), row["score"], row["scored_posts"], row["interactions_total"])


def without_best_post(row: dict) -> Topic | None:
    """Return the topic without its most engaged post of the last 24 hours; None when no post has interactions.

    Posts are `[item, source, channel, interactions, score]`.
    """

    best = max((post for post in row["day"] if post[3] is not None), key=lambda post: (post[3], post[0]), default=None)
    if best is None:
        return None
    rest = [post for post in row["day"] if post is not best]
    scores = [post[4] for post in rest if post[4] is not None]
    return Topic(row["id"], len(rest), len({post[2] for post in rest if post[2]}), len({post[1] for post in rest}),
                 sum(scores) / len(scores) if scores else None, len(scores), row["interactions_total"] - best[3])


def causes(runs: list[dict]) -> dict:
    """Split the failures of criterion 2, to explain them; written after the result and no criterion.

    Returns:
        Failures when only the engagement or only the posts, channels and sources change, those of topics with exactly the
        minimum of scored posts, and cases and failures inside the first ten ranks of the new and the old order.
    """

    counted: Counter[str] = Counter()
    for run in runs:
        topics = [topic_of(row) for row in run["topics"]]
        new, old = new_order(topics), old_order(topics)
        for position, row in enumerate(run["topics"]):
            changed, topic = without_best_post(row), topics[position]
            if not changed:
                continue

            def fails(replacement: Topic, before: list[str], order: Callable[[list[Topic]], list[str]]) -> bool:
                """Tell whether swapping the topic for `replacement` moves it more than allowed."""

                after = order([*topics[:position], replacement, *topics[position + 1:]])  # noqa: B023 (called in this iteration only)
                return abs(after.index(replacement.id) - before.index(replacement.id)) > MAX_SHIFT

            failed = fails(changed, new, new_order)
            counted["engagement_only"] += fails(replace(topic, score=changed.score, scored_posts=changed.scored_posts), new, new_order)
            counted["counts_only"] += fails(replace(changed, score=topic.score, scored_posts=topic.scored_posts), new, new_order)
            counted["exactly_five_scored_posts"] += failed and topic.scored_posts == MIN_ENGAGEMENT_POSTS
            if new.index(topic.id) < TOP:
                counted["top_ten_cases"] += 1
                counted["top_ten"] += failed
            if old.index(topic.id) < TOP:
                counted["old_top_ten_cases"] += 1
                counted["old_top_ten"] += fails(changed, old, old_order)
    return dict(counted)


def measure(series: str, runs: list[dict]) -> dict:
    """Return every number of criteria 1 to 3 for one series."""

    shifts: dict[str, list[dict]] = {"new": [], "old": []}
    press, sizes, moved, coverage = [], [], [], {}
    for index, run in enumerate(runs, 1):
        topics = [topic_of(row) for row in run["topics"]]
        orders = {"new": new_order(topics), "old": old_order(topics)}
        sizes.append(len(topics))
        for source, (posts, read) in run["coverage"].items():
            total = coverage.setdefault(source, [0, 0])
            total[0] += posts
            total[1] += read
        moved += [abs(orders["new"].index(topic.id) - orders["old"].index(topic.id)) for topic in topics]
        reference = without_engagement(topics)
        for position, row in enumerate(run["topics"]):
            changed = without_best_post(row)
            if changed:
                replaced = [*topics[:position], changed, *topics[position + 1:]]
                for name, order in (("new", new_order), ("old", old_order)):
                    before, after = orders[name].index(row["id"]) + 1, order(replaced).index(row["id"]) + 1
                    shifts[name].append({"run": index, "topic": row["id"], "name": row["name"], "posts": row["posts"], "scored_posts": row["scored_posts"],
                                         "before": before, "after": after})
            if row["posts"] and row["sources"].get("news", 0) * 2 > row["posts"]:
                rank, expected = orders["new"].index(row["id"]) + 1, reference.index(row["id"]) + 1
                press.append({"run": index, "topic": row["id"], "name": row["name"], "news": row["sources"]["news"], "posts": row["posts"],
                              "scored_posts": row["scored_posts"], "of": len(topics), "reference": expected, "new": rank,
                              "old": orders["old"].index(row["id"]) + 1,
                              "dropped": expected * 2 <= len(topics) and rank * 4 > len(topics) * 3})
    summary = {}
    for name, cases in shifts.items():
        sizes_of = Counter(abs(case["after"] - case["before"]) for case in cases)
        summary[name] = {"cases": len(cases), "by_shift": {str(size): sizes_of[size] for size in sorted(sizes_of)},
                         "over_limit": [case for case in cases if abs(case["after"] - case["before"]) > MAX_SHIFT]}
    press_shifts = [case["new"] - case["reference"] for case in press]
    return {
        "series": series, "runs": len(runs), "ranked_per_run": {"min": min(sizes), "median": median(sizes), "max": max(sizes)},
        "metrics_read": {source: round(read / posts, 4) for source, (posts, read) in sorted(coverage.items())},
        "criterion_1": {"rows": sum(run["rows"] for run in runs), "differing": sum(len(run["differing"]) for run in runs)},
        "criterion_2": summary,
        "criterion_2_causes": causes(runs),
        "criterion_3": {"cases": len(press), "topics": len({case["topic"] for case in press}), "without_score": sum(case["scored_posts"] < 5 for case in press),
                        "mean_shift": round(mean(press_shifts), 3) if press else None, "worst_shift": max(press_shifts, default=None),
                        "dropped": [case for case in press if case["dropped"]],
                        "mean_shift_from_old": round(mean(case["new"] - case["old"] for case in press), 3) if press else None},
        "moved_from_old": {"mean": round(mean(moved), 2), "max": max(moved)},
    }


def tables(series: str, runs: list[dict]) -> str:
    """Return the first ten ranks of both rankings for the runs chosen in advance."""

    lines = []
    for index in SHOWN_RUNS:
        run = runs[index - 1]
        topics = [topic_of(row) for row in run["topics"]]
        rows, new, old = {row["id"]: row for row in run["topics"]}, new_order(topics), old_order(topics)
        lines += [f"## `{series}`, run {index} ({run['at'][:16].replace('T', ' ')} UTC), {len(topics)} trend đang mở", "",
                  "| Hạng | Bảng cũ | Bài | Bảng mới | Bài | Nguồn | Kênh | Tương tác | Hạng cũ |", "|---:|---|---:|---|---:|---:|---:|---:|---:|"]
        for rank, (before, after) in enumerate(zip(old[:TOP], new[:TOP], strict=True), 1):
            row = rows[after]
            score = f"{row['score']:.2f}".replace(".", ",") if row["scored_posts"] >= 5 else "không tính"
            lines.append(f"| {rank} | {rows[before]['name']} | {rows[before]['posts']} | {row['name']} | {row['posts']} | {len(row['sources'])} | "
                         f"{row['channels']} | {score} | {old.index(after) + 1} |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    """Write results/summary.json and results/tables.md."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("activity", type=Path)
    arguments = parser.parse_args()
    exported = json.loads(arguments.activity.read_text(encoding="utf-8"))
    RESULTS.mkdir(exist_ok=True)
    summary = [measure(series, runs) for series, runs in exported.items()]
    (RESULTS / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (RESULTS / "tables.md").write_text("# Mười hạng đầu, bảng cũ và bảng mới\n\nCột từ \"Bảng mới\" trở đi nói về topic của bảng mới. "
                                       "Tương tác là điểm trung bình 0 tới 1 so với bài cùng nguồn, cùng tuổi.\n\n"
                                       + "\n".join(tables(series, runs) for series, runs in exported.items()), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
