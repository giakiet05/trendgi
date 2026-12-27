"""Replay stored writings through the event filter and score it against the hand labels.

Usage: `python run_filter.py <events.json> <labels.json> <out.json>`. The writer is not called: each writing's events are
judged against what the filter let through before, then merged with the daily limit, as ANALYZE_TOPICS does.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from trend_processor.config import LLMSettings
from trend_processor.processing.event_filter import LLMEventFilter, worth_recording
from trend_processor.steps.analyze_topics import merge_events

MIN_PROBABILITY = 0.70
START = datetime(2026, 12, 8, tzinfo=timezone.utc)


def replay(topic: dict, judge: LLMEventFilter) -> dict:
    """Run one topic; events carry their number in the topic so the labels can find them."""

    recorded: list[dict] = []
    passed: list[int] = []
    verdicts: list[dict] = []
    missing: list[float] = []
    calls = failed = tokens = number = 0
    for run, writing in enumerate(topic["writings"]):
        new = [{**event, "number": number + offset} for offset, event in enumerate(writing)]
        number += len(new)
        if not new:
            continue
        answer = judge.check(topic["subject"], topic["matter"], recorded, new, topic["summaries"][run])
        calls, failed, tokens = calls + 1, failed + (not answer.verdicts), tokens + answer.usage.get("input_tokens", 0)
        verdicts += [{"number": event["number"], "repeat": round(verdict.repeat, 3), "view": round(verdict.view, 3)}
                     for event, verdict in zip(new, answer.verdicts, strict=False)]
        missing.append(round(answer.missing, 3))
        kept = worth_recording(new, answer.verdicts, MIN_PROBABILITY)
        passed += [event["number"] for event in kept]
        recorded = merge_events(recorded, kept, run_id=str(run), evaluated_at=START + timedelta(hours=6 * run))
    return {"topic_id": topic["topic_id"], "events": number, "passed": passed, "stored": [event["number"] for event in recorded],
            "verdicts": verdicts, "missing": missing, "calls": calls, "failed": failed, "input_tokens": tokens}


def score(topic: dict, result: dict, labels: dict) -> dict:
    """Compare what passed and what is stored with the labels; unclear events count neither way."""

    repeats = {int(key): value for key, value in labels["repeats"].items()}
    views, unclear = set(labels["views"]), set(labels["unclear"])
    majors = {number for number, event in enumerate(event for writing in topic["writings"] for event in writing) if event["major"]}
    passed, stored = set(result["passed"]), set(result["stored"])
    facts = set(range(result["events"])) - views - unclear - set(repeats)
    # A fact survives when it passed, or when a later telling of it did.
    lost = {fact for fact in facts - passed if not any(fact in told and later in passed for later, told in repeats.items())}
    return {"topic": result["topic_id"][:8], "events": result["events"], "passed": len(passed), "stored": len(stored),
            "views_stored": sorted(views & stored), "repeats_stored": sorted(later for later, told in repeats.items() if later in stored and stored & set(told)),
            "facts": len(facts), "lost": sorted(lost), "lost_major": sorted(lost & majors)}


def main() -> None:
    """Run every topic once and print the scores."""

    source, label_path, out = sys.argv[1:]
    with open(source, encoding="utf-8") as file:
        topics = json.load(file)
    with open(label_path, encoding="utf-8") as file:
        labels = json.load(file)
    judge = LLMEventFilter(LLMSettings.from_env(os.environ))
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda topic: replay(topic, judge), topics))
    rows = [score(topic, result, labels[topic["topic_id"][:8]]) for topic, result in zip(topics, results, strict=True)]
    total = {key: sum(row[key] if isinstance(row[key], int) else len(row[key]) for row in rows)
             for key in ("events", "passed", "stored", "views_stored", "repeats_stored", "facts", "lost", "lost_major")}
    for row in rows:
        print(row)
    print(total, "| views", f"{total['views_stored'] / total['stored']:.1%}", "| facts lost", f"{total['lost'] / total['facts']:.1%}",
          "| calls", sum(row["calls"] for row in results), "failed", sum(row["failed"] for row in results),
          "input tokens", sum(row["input_tokens"] for row in results))
    print("missing event", [(row["topic_id"][:8], value) for row in results for value in row["missing"] if value >= MIN_PROBABILITY],
          "of", sum(len(row["missing"]) for row in results), "| highest other", max(value for row in results for value in row["missing"] if value < MIN_PROBABILITY))
    with open(out, "w", encoding="utf-8") as file:
        json.dump({"total": total, "topics": rows, "runs": results}, file, indent=1)


main()
