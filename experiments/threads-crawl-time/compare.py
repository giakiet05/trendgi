"""Compare recorded Threads runs before and after the crawl-time change; reads exports only, crawls nothing.

Usage: python compare.py old.log new.log raw.jsonl [--stall-since 2026-12-25T10:20:00Z]
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import defaultdict

from analyze import attach_posts, load_runs, seconds

METRICS = ("likes", "comments", "reposts")
RESAMPLES = 5000


def span(row: dict) -> float:
    """Return the seconds one target took, including the pause before it."""

    return row["end"] - row["start"]


def interval(values: list[float]) -> str:
    """Format the middle 95% of bootstrap values."""

    ordered = sorted(values)
    return f"95% {ordered[int(len(ordered) * 0.025)]:.2f}..{ordered[int(len(ordered) * 0.975)]:.2f}"


def saving(before: list[float], after: list[float]) -> float:
    """Return the share of mean time saved."""

    return 1 - statistics.mean(after) / statistics.mean(before)


def visits(rows: list[dict], kinds: tuple[str, ...]) -> list[dict]:
    """Keep visits of the given kinds, without the first of a poll because it includes the browser start."""

    return [row for row in rows if row["kind"] in kinds and not row["first"]]


def compare_targets(old: list[dict], new: list[dict]) -> None:
    """Compare time and posts on targets both versions visited, each target weighing the same."""

    print("\nsame targets, first visit of each poll left out")
    for kinds in (("seed",), ("keyword",), ("seed", "keyword")):
        sides = [defaultdict(list), defaultdict(list)]
        for side, rows in zip(sides, (old, new)):
            for row in visits(rows, kinds):
                side[row["target"]].append(row)
        shared = sorted(set(sides[0]) & set(sides[1]))
        if not shared:
            continue
        pairs = [tuple(statistics.mean(measure(row) for row in side[target])
                       for measure in (span, lambda row: len(row["posts"])) for side in sides) for target in shared]
        draws = [random.choices(pairs, k=len(pairs)) for _ in range(RESAMPLES)]
        rate = lambda part: saving([pair[0] for pair in part], [pair[1] for pair in part])
        means = [statistics.mean(pair[index] for pair in pairs) for index in range(4)]
        print(f"{'+'.join(kinds):13} targets {len(shared):3}, visits {sum(len(sides[0][t]) for t in shared)} -> "
              f"{sum(len(sides[1][t]) for t in shared)}, s {means[0]:.1f} -> {means[1]:.1f}, saving {rate(pairs):.2f} "
              f"({interval([rate(draw) for draw in draws])}), faster on {sum(pair[1] < pair[0] for pair in pairs)}, "
              f"posts {means[2]:.2f} -> {means[3]:.2f}")


def compare_endings(old: list[dict], new: list[dict]) -> None:
    """Compare visits that ended for the same reason, so a different mix of targets matters less."""

    print("\nsame ending, first visit of each poll left out")
    for kind in ("seed", "keyword"):
        for stop in ("OLDER_THAN_SINCE", "NO_NEW_POSTS_OBSERVED", "ITEM_LIMIT_REACHED"):
            sides = [[row for row in visits(rows, (kind,)) if row["stop"] == stop] for rows in (old, new)]
            if not all(sides):
                continue
            times = [[span(row) for row in side] for side in sides]
            draws = [saving(*(random.choices(part, k=len(part)) for part in times)) for _ in range(RESAMPLES)]
            posts = [statistics.mean(len(row["posts"]) for row in side) for side in sides]
            print(f"{kind:8} {stop:22} visits {len(sides[0])} -> {len(sides[1])}, s {statistics.mean(times[0]):.1f} -> "
                  f"{statistics.mean(times[1]):.1f}, saving {saving(*times):.2f} ({interval(draws)}), posts {posts[0]:.2f} -> {posts[1]:.2f}")


def compare_failures(old: list[dict], new: list[dict]) -> None:
    """List how the targets that failed on the new version did on the old one."""

    for name, rows in (("old", old), ("new", new)):
        part = [row for row in rows if row["kind"] != "feed"]
        print(f"\n{name}: failed {sum(row['failed'] for row in part)} of {len(part)} seed and keyword visits", end="")
    print()
    for target in sorted({row["target"] for row in new if row["failed"] and row["kind"] != "feed"}):
        earlier = [row for row in old if row["target"] == target]
        print(f"  {target}: failed {sum(row['failed'] for row in earlier)} of {len(earlier)} old visits")


def compare_feed(periods: dict[str, list[dict]]) -> None:
    """Describe feed runs by state; a run that waited 30 s without any new card counts as stalled."""

    print("\nfeed")
    for name, rows in periods.items():
        feeds = [row for row in rows if row["kind"] == "feed"]
        for state, stalled in (("stalled", True), ("running", False)):
            part = [row for row in feeds if (row["stop"] == "NO_NEW_POSTS_OBSERVED") == stalled]
            if not part:
                print(f"{name:13} {state} 0 of {len(feeds)}")
                continue
            rate = lambda rows: sum(len(row["posts"]) for row in rows) / sum(map(span, rows)) * 60
            posts = [fields for row in part for _, _, fields in row["posts"]]
            shares = "/".join(f"{sum(metric in fields for fields in posts) / max(1, len(posts)):.0%}" for metric in METRICS)
            print(f"{name:13} {state} {len(part)} of {len(feeds)}: s/run {statistics.mean(map(span, part)):.0f}, "
                  f"posts/run {statistics.mean(len(row['posts']) for row in part):.0f}, posts/min {rate(part):.1f} "
                  f"({interval([rate(random.choices(part, k=len(part))) for _ in range(RESAMPLES)])}), "
                  f"0-4 posts {sum(len(row['posts']) <= 4 for row in part)}, likes/comments/reposts {shares}")
        streak = longest = 0
        for row in feeds:
            streak = 0 if row["stop"] == "NO_NEW_POSTS_OBSERVED" else streak + 1
            longest = max(longest, streak)
        print(f"{name:13} longest streak without a stall: {longest}")


def compare_counts(old: list[dict], new: list[dict]) -> None:
    """Check posts both versions read: a count present before and missing now would be a loss."""

    latest: dict[str, tuple[float, set]] = {}
    for row in old:
        for offset, post, fields in row["posts"]:
            latest[post] = max(latest.get(post, (0.0, set())), (row["start"] + offset, fields), key=lambda item: item[0])
    print("\nposts read by both versions")
    for kind in ("seed", "keyword", "feed"):
        both = [(latest[post][1], fields) for row in new if row["kind"] == kind for _, post, fields in row["posts"] if post in latest]
        changes = ", ".join(f"{metric} lost {sum(metric in was and metric not in now for was, now in both)} "
                            f"gained {sum(metric not in was and metric in now for was, now in both)}" for metric in METRICS)
        print(f"{kind:8} {len(both):4} posts: {changes}")


def compare_recall(old: list[dict], new: list[dict], raw: str) -> None:
    """Count posts a seed visit should have shown (known from any visit, inside the span it read) but did not."""

    published, by_author = {}, defaultdict(set)
    for line in open(raw, encoding="utf-8"):
        post = json.loads(line)
        if post["published_at"]:
            published[post["external_id"]] = seconds(post["published_at"])
            by_author[(post["author"] or {}).get("username")].add(post["external_id"])
    print("\nknown seed posts inside the span a visit read")
    for name, rows in (("old", old), ("new", new)):
        checked = expected = missed = 0
        for row in rows:
            read = {post for _, post, _ in row["posts"] if post in published}
            if row["kind"] != "seed" or row["stop"] != "OLDER_THAN_SINCE" or not read:
                continue
            oldest = min(published[post] for post in read)
            known = {post for post in by_author[row["target"]] if oldest <= published[post] <= row["start"]} | read
            checked, expected, missed = checked + 1, expected + len(known), missed + len(known - read)
        print(f"{name}: visits {checked}, known {expected}, missed {missed} ({missed / max(1, expected):.1%})")


def main() -> None:
    """Print every table used by the live comparison in REPORT.md."""

    parser = argparse.ArgumentParser()
    parser.add_argument("old_log")
    parser.add_argument("new_log")
    parser.add_argument("raw")
    parser.add_argument("--stall-since", default="2026-12-25T10:20:00Z", help="when the feed began to stall on the old version")
    args = parser.parse_args()
    random.seed(1)
    old, new = (load_runs(path, 0.0, float("inf")) for path in (args.old_log, args.new_log))
    for name, rows in (("old", old), ("new", new)):
        print(f"{name}: polls {len({row['poll'] for row in rows})}, targets {len(rows)}, matched/in window {attach_posts(rows, args.raw)}, "
              f"seed and keyword share of time {sum(span(row) for row in rows if row['kind'] != 'feed') / sum(map(span, rows)):.0%}")
    compare_targets(old, new)
    compare_endings(old, new)
    compare_failures(old, new)
    split = seconds(args.stall_since)
    compare_feed({"old, earlier": [row for row in old if row["start"] < split],
                  "old, later": [row for row in old if row["start"] >= split], "new": new})
    compare_counts(old, new)
    compare_recall(old, new, args.raw)


if __name__ == "__main__":
    main()
