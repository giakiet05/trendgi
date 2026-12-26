"""Replay recorded Threads runs offline: time per target, new posts per minute, and feed interval/length trade-offs.

Inputs are read-only exports, so nothing is crawled:
    docker logs deploy-threads-scraper-1 > threads.log 2>&1
    kafka-console-consumer.sh --topic raw-threads --partition 0 --offset FIRST ... > raw.jsonl
Reading one partition by offset joins no consumer group and commits nothing.

Usage: python analyze.py threads.log raw.jsonl [--since 2026-12-25T06:46:00Z --until 2026-12-25T23:27:00Z]
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter, defaultdict
from datetime import datetime

ENDINGS = ("target_completed", "target_failed", "target_timed_out")
INTERVALS_MINUTES = (0, 15, 20, 30, 45, 60, 90, 120, 180)
LENGTHS_SECONDS = (30, 45, 60, 90, 120, 180, 240, 300, 420, 601)


def seconds(value: str) -> float:
    """Convert an ISO timestamp ending in Z to epoch seconds."""

    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def kind_of(target: str) -> str:
    """Classify a target ID as feed, keyword or seed."""

    return "feed" if target.startswith("feed:") else "keyword" if target.startswith("keyword:") else "seed"


def load_runs(path: str, since: float, until: float) -> list[dict]:
    """Return one row per finished target of the polls that started inside the window.

    A target starts when the previous one ended, so its time includes the pause before it (and the browser
    start for the first target of a poll).
    """

    rows, state = [], {}
    for line in open(path, encoding="utf-8"):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        poll = event.get("poll_id")
        if not poll or "timestamp" not in event:
            continue
        at = seconds(event["timestamp"])
        if event["event"] == "poll_started" and since <= at <= until:
            state[poll] = {"at": at, "stop": None, "first": True}
        current = state.get(poll)
        if current is None:
            continue
        if event["event"] == "collection_stopped":
            current["stop"] = event["error_code"]
        if event["event"] in ENDINGS:
            rows.append({"poll": poll, "target": event["target_id"], "kind": kind_of(event["target_id"]), "start": current["at"],
                         "end": at, "stop": current["stop"] or event.get("error_code"), "failed": event["event"] != ENDINGS[0],
                         "first": current["first"], "posts": []})
            current.update(at=at, stop=None, first=False)
    return rows


def attach_posts(rows: list[dict], path: str) -> tuple[int, int]:
    """Attach (seconds into the target, post ID, fields present) to rows; return matched and total messages in the window."""

    by_target = defaultdict(list)
    for row in rows:
        by_target[row["target"]].append(row)
    low, high = min(row["start"] for row in rows), max(row["end"] for row in rows)
    matched = total = 0
    for line in open(path, encoding="utf-8"):
        post = json.loads(line)
        at = seconds(post["collected_at"])
        if not low - 1 <= at <= high + 1:
            continue
        total += 1
        found = post["discovery"]
        target = f"keyword:{found['query']}" if found["query"] else found["target"] or f"{(post['author'] or {}).get('username')}"
        for row in by_target.get(target, ()):
            if row["start"] - 1 <= at <= row["end"] + 1:
                metrics = post["metrics"] or {}
                fields = {name for name in ("likes", "comments", "reposts") if metrics.get(name) is not None}
                row["posts"].append((at - row["start"], post["external_id"], fields))
                matched += 1
                break
    return matched, total


def main() -> None:
    """Print every table used by REPORT.md."""

    parser = argparse.ArgumentParser()
    parser.add_argument("log")
    parser.add_argument("raw")
    parser.add_argument("--since", default="2000-01-01T00:00:00Z")
    parser.add_argument("--until", default="2100-01-01T00:00:00Z")
    args = parser.parse_args()
    rows = load_runs(args.log, seconds(args.since), seconds(args.until))
    print("messages matched to a target / in window:", attach_posts(rows, args.raw))
    wall = (max(row["end"] for row in rows) - min(row["start"] for row in rows)) / 3600
    busy = sum(row["end"] - row["start"] for row in rows)
    print(f"polls {len({row['poll'] for row in rows})}, targets {len(rows)}, wall {wall:.1f} h, busy {busy / 3600:.1f} h")

    seen: set[str] = set()
    fresh: Counter = Counter()
    for row in rows:
        row["fresh"] = 0
        for _, post, _ in row["posts"]:
            if post not in seen:
                seen.add(post)
                row["fresh"] += 1
        fresh[row["kind"]] += row["fresh"]
    print("\nkind      targets  seconds  s/target  messages  new  new/min  likes  comments  reposts")
    for kind in ("seed", "keyword", "feed"):
        part = [row for row in rows if row["kind"] == kind]
        spent = sum(row["end"] - row["start"] for row in part)
        posts = [post for row in part for post in row["posts"]]
        share = [sum(name in fields for _, _, fields in posts) / max(1, len(posts)) for name in ("likes", "comments", "reposts")]
        print(f"{kind:8} {len(part):7} {spent:8.0f} {spent / len(part):9.1f} {len(posts):9} {fresh[kind]:5} {fresh[kind] / spent * 60:7.1f}  "
              + "  ".join(f"{value:.0%}" for value in share))

    print("\nstop reasons without the feed")
    groups = defaultdict(list)
    for row in rows:
        if row["kind"] != "feed":
            groups[(row["kind"], row["stop"], "failed" if row["failed"] else "ok")].append(row)
    for key, part in sorted(groups.items(), key=lambda item: -sum(row["end"] - row["start"] for row in item[1])):
        spans = [row["end"] - row["start"] for row in part]
        print(key, len(part), f"total {sum(spans):.0f} s, median {statistics.median(spans):.1f} s")

    feeds = [row for row in rows if row["kind"] == "feed"]
    everything = {post for row in rows for _, post, _ in row["posts"]}
    other = {post for row in rows if row["kind"] != "feed" for _, post, _ in row["posts"]}
    rest = busy - sum(row["end"] - row["start"] for row in feeds)

    def simulate(interval: float, length: float) -> None:
        """Keep recorded feed runs at least `interval` seconds apart, cut each at `length` seconds, print the outcome."""

        kept, last, spent, runs = set(other), None, 0.0, 0
        for row in feeds:
            if last is not None and row["start"] - last < interval:
                continue
            last, runs = row["start"], runs + 1
            spent += min(length, row["end"] - row["start"])
            kept |= {post for offset, post, _ in row["posts"] if offset <= length}
        gained = len(kept) - len(other)
        print(f"every {interval / 60:4.0f} min, cut {length:4.0f} s: runs {runs:3}, unique {len(kept):6} ({len(kept) / len(everything):4.0%}), "
              f"busy {(rest + spent) / busy:4.0%}, feed-only new/min {gained / spent * 60:5.1f}, unique per busy hour {len(kept) / (rest + spent) * 3600:5.0f}")

    print("\nfeed interval, full length")
    for minutes in INTERVALS_MINUTES:
        simulate(minutes * 60, 601)
    print("\nfeed length, every poll")
    for length in LENGTHS_SECONDS:
        simulate(0, length)
    print("\nexpected time after the change, same posts")
    idle_saved = 20 * 1.5 - 12
    for name, part in (("seed+keyword", [row for row in rows if row["kind"] != "feed"]), ("feed", feeds)):
        spent = sum(row["end"] - row["start"] for row in part)
        idle = 0.0 if name == "feed" else idle_saved * sum(row["stop"] == "NO_NEW_POSTS_OBSERVED" for row in part)
        # Ceiling: the first wait drops from 2.5 to 0.5 s and every scroll that brought posts from 1.5 to 0.5 s.
        loads = sum(max(0, len({round(offset) for offset, _, _ in row["posts"]}) - 1) for row in part)
        ceiling = idle + 2.0 * len(part) + 1.0 * loads
        print(f"{name:12} now {spent:.0f} s; certain saving {idle:.0f} s ({idle / spent:.0%}); at most {ceiling:.0f} s ({ceiling / spent:.0%})")
    print("\nrepeat share of a feed run by gap since the previous run")
    gaps = defaultdict(list)
    before: set[str] = set()
    previous = None
    for row in feeds:
        ids = {post for _, post, _ in row["posts"]}
        if previous is not None and len(ids) >= 20:
            gap = (row["start"] - previous) / 60
            gaps["<5" if gap < 5 else "5-10" if gap < 10 else "10-15" if gap < 15 else "15-30" if gap < 30 else "30+"].append(len(ids & before) / len(ids))
        before |= ids
        previous = row["end"]
    for name, shares in gaps.items():
        print(f"{name:6} min: runs {len(shares):3}, repeated {statistics.mean(shares):.0%}")


if __name__ == "__main__":
    main()
