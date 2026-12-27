"""Measure logged-out Facebook collection from a scraper log and, optionally, its Kafka events.

Reads files only. Export them first (see REPORT.md), then:
    python measure.py scraper.log [events.jsonl] [--since 2026-12-26T01:18]
"""

import argparse
import collections
import json
from datetime import datetime
from pathlib import Path

BLOCK_CODES = {"FACEBOOK_THROTTLED", "FACEBOOK_HTTP_429", "SEARCH_BLOCKED", "LOGIN_REQUIRED", "AUTH_REQUIRED"}
METRICS = ("likes", "comments", "shares")


def when(value: str) -> datetime:
    """Parse an ISO timestamp."""

    return datetime.fromisoformat(value)


def rows(path: Path) -> list[dict]:
    """Return the JSON objects of a file with one per line; other lines are ignored."""

    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("{"):
            try:
                found.append(json.loads(line))
            except ValueError:
                continue
    return found


def quantile(values: list[float], share: float) -> float | None:
    """Return the value at a share of the sorted list, or None for an empty list."""

    return round(sorted(values)[int(share * (len(values) - 1))], 1) if values else None


def kind(target: str) -> str:
    """Classify a target ID as keyword, group or page."""

    return "keyword" if target.startswith("keyword:") else "group" if target.startswith("groups/") else "page"


def measure_log(events: list[dict]) -> None:
    """Print yield, time per target, failures, refreshes and posts lost from the log events."""

    seconds, yields = collections.defaultdict(list), collections.defaultdict(list)
    failures, blocks, refreshes, polls = collections.Counter(), collections.Counter(), collections.Counter(), []
    stops, old, previous = [], {}, None
    for event in sorted(events, key=lambda row: row["timestamp"]):
        name, target, code, at = event["event"], event.get("target_id") or "", event.get("error_code"), when(event["timestamp"])
        if name in {"target_failed", "poll_stopped", "refresh_failed"} and code in BLOCK_CODES:
            blocks[code] += 1
        if name == "poll_started":
            previous = at
            polls.append({"start": at, "end": at, "targets": 0, "items": 0})
        elif name == "old_posts_skipped":
            old[(event["poll_id"], target)] = event["item_count"]
        elif name == "page_collection_stopped":
            stops.append((event["poll_id"], target, code, event["item_count"], event.get("response_count") or 0))
        elif name.startswith("refresh_"):
            refreshes[name if code is None else f"{name}:{code}"] += 1
        elif name in {"target_completed", "target_failed"} and polls:
            seconds[kind(target)].append((at - previous).total_seconds())
            previous = at
            polls[-1]["targets"] += 1
            if name == "target_failed":
                failures[(kind(target), code)] += 1
            else:
                yields[kind(target)].append(event["item_count"])
        elif name == "poll_completed" and polls:
            polls[-1].update(end=at, items=event.get("item_count") or 0)
    done = [poll for poll in polls if poll["end"] > poll["start"]]
    print(f"polls {len(done)}, targets {sum(poll['targets'] for poll in done)}, posts published {sum(poll['items'] for poll in done)}")
    if done:
        hours = (done[-1]["end"] - done[0]["start"]).total_seconds() / 3600
        busy = sum((poll["end"] - poll["start"]).total_seconds() for poll in done) / 3600
        total = sum(poll["targets"] for poll in done)
        print(f"targets per hour: {total / hours:.0f} over {hours:.2f} h, {total / busy:.0f} while polling")
    for name in ("page", "group", "keyword"):
        found = yields[name]
        print(f"{name}: completed {len(found)}, posts {sum(found)}, mean {sum(found) / max(1, len(found)):.1f}, empty {found.count(0)}, "
              f"seconds per target with pause p50 {quantile(seconds[name], .5)} p90 {quantile(seconds[name], .9)}")
    print("failed targets", dict(failures))
    print("block signals", dict(blocks) or "none")
    print("refreshes", dict(refreshes) or "none")
    # A Page's responses carry three posts each together with the server-rendered one; a Group's carry one more.
    walled = [(items + old.get((poll, target), 0), (kind(target) == "group") + 3 * responses)
              for poll, target, code, items, responses in stops if code == "LOGIN_WALL"]
    missing = sum(max(0, expected - seen) for seen, expected in walled)
    seen = sum(seen for seen, _ in walled)
    print(f"walled visits {len(walled)}: posts read {seen}, posts in responses that were not read {missing} "
          f"({missing / max(1, missing + seen):.1%}) on {sum(expected > seen for seen, expected in walled)} visits")
    print(f"visible posts dropped by age {sum(old.values())}")


def measure_events(events: list[dict]) -> None:
    """Print the share of observations with all three counters, and the growth seen by refreshes."""

    def full(event: dict) -> bool:
        """Tell whether likes, comments and shares were all observed."""

        return all((event["metrics"] or {}).get(name) is not None for name in METRICS)

    print(f"events {len(events)}, with likes, comments and shares {sum(map(full, events)) / max(1, len(events)):.1%}")
    groups = collections.defaultdict(list)
    for event in events:
        groups[(event["source_specific"]["facebook"]["surface"], event["content_type"])].append(full(event))
    for key, values in sorted(groups.items()):
        print("  ", *key, len(values), f"{sum(values) / len(values):.1%}")
    seen: dict[str, dict] = {}
    growth = []
    for event in sorted(events, key=lambda row: row["collected_at"]):
        earlier, seen[event["external_id"]] = seen.get(event["external_id"]), event
        refreshed = event["source_specific"]["facebook"]["surface"] == "permalink" and event["discovery"]["target"]
        if earlier and refreshed and full(earlier) and full(event):
            growth.append((sum(earlier["metrics"][name] for name in METRICS), sum(event["metrics"][name] for name in METRICS)))
    if growth:
        print(f"refreshed posts {len(growth)}: engagement {sum(before for before, _ in growth)} -> {sum(after for _, after in growth)}")


def main() -> None:
    """Parse the arguments and print both measurements."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("events", type=Path, nargs="?")
    parser.add_argument("--since", default="", help="Ignore log lines and events before this ISO UTC prefix")
    args = parser.parse_args()
    measure_log([row for row in rows(args.log) if row.get("timestamp", "") >= args.since and row.get("event") != "scraper_failure_diagnostic"])
    if args.events:
        measure_events([row for row in rows(args.events) if row["collected_at"] >= args.since])


if __name__ == "__main__":
    main()
