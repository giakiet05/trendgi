"""Count what the trial can count by itself; repeated and opinion-only events are read by hand.

Usage: `python measure.py trial.bson result.json [listing.txt]` (needs pymongo for BSON). The listing puts old and new timelines side by side.
"""

from __future__ import annotations

import json
import sys
from collections import Counter

import bson


def day_of(event: dict) -> str:
    """Return the day of an event, `?` when it has none."""

    return event.get("date") or "?"


def main() -> None:
    """Print the counts of the plan's criteria and write the listing."""

    old_events: dict[str, list[dict]] = {}
    with open(sys.argv[1], "rb") as source:
        for entry in bson.decode_file_iter(source):
            if entry["collection"] == "old_analyses":
                old_events.setdefault(entry["row"]["topic_id"], []).extend(entry["row"].get("new_events") or [])
    with open(sys.argv[2], encoding="utf-8") as source:
        result = json.load(source)
    writings = result["writings"]
    ok = [row for row in writings if row["status"] == "OK"]
    print("calls", result["calls"], "| written", len(ok), "| tokens in/out", *(sum(row["usage"][key] for row in ok) for key in ("input_tokens", "output_tokens")))
    print("posts read already but shown as new:", sum(row["fresh_already_read"] for row in writings),
          "| same posts when loaded again:", sum(row["same_reading"] for row in writings), "/", len(writings))
    print("five actions on both sides:", sum(all(len(actions) == 5 for actions in row["actions"].values()) for row in ok), "/", len(ok),
          "| risk reason:", sum(bool(row["risk_reason"]) for row in ok))
    lines = []
    for topic in result["topics"]:
        old, new = old_events.get(topic["topic_id"], []), topic["new"]["events"]
        written = [event for row in ok if row["topic_id"] == topic["topic_id"] for event in row["written_events"]]
        most = [max(Counter(map(day_of, events)).values(), default=0) for events in (old, new)]
        print(topic["order"], topic["topic_id"][:8], f"events old {len(old)} new {len(new)} (written {len(written)})", f"most in a day old {most[0]} new {most[1]}",
              f"major old {sum(event['major'] for event in old)} new {sum(event['major'] for event in new)}")
        for title, events in (("OLD", old), ("NEW", new)):
            lines.append(f"\n## {topic['order']} {title} {topic['old_name'] if title == 'OLD' else topic['new']['name']}")
            lines += [f"{number}. {day_of(event)[5:]} {'*' if event['major'] else ' '} {event['text']}"
                      for number, event in enumerate(sorted(events, key=day_of), 1)]
    if len(sys.argv) > 3:
        with open(sys.argv[3], "w", encoding="utf-8") as target:
            target.write("\n".join(lines))


main()
