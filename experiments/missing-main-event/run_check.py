"""Ask the judge whether a writing's events leave out the main happening, on real writings and on ones with it removed.

Usage: `python run_check.py <trial result.json> <repeat.json> <holdout.json> <out.json>`. No writer is called.
Two wordings are compared: `main` looks at the topic's matter, `summary` at what the writing's own summary reports.
"""

from __future__ import annotations

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from trend_processor.config import LLMSettings
from trend_processor.processing.event_filter import render_events
from trend_processor.processing.llm_common import YES, LazyClient, ask, yes_no_question
from trend_processor.steps.analyze_topics import merge_events

DEATH = re.compile("qua đời ở tuổi|qua đời sau khoảng")
QUESTIONS = [
    yes_no_question("main", "No recorded or new event states the central happening that the topic matter is about; the events only tell what "
                            "came before, after or around it."),
    yes_no_question("summary", "The written summary reports a major happening of the topic that no recorded or new event states."),
]


def cases(trial: dict, repeat: dict, holdout: list[dict]) -> list[dict]:
    """Build every case: name, subject, matter, summary, recorded and new events."""

    found = []
    for topic in trial["topics"]:
        recorded: list[dict] = []
        for number, row in enumerate(row for row in trial["writings"] if row["topic_id"] == topic["topic_id"]):
            found.append({"name": f"trial {topic['topic_id'][:8]} w{number}", "subject": topic["new"]["name"], "matter": topic["new"]["matter"],
                          "summary": row["summary"], "recorded": recorded, "new": row["written_events"]})
            recorded = merge_events(recorded, row["written_events"], run_id=str(number), evaluated_at=datetime.fromisoformat(row["evaluated_at"]))
    base = next(case for case in found if case["name"].startswith("trial f27694b6"))
    for number, row in enumerate(repeat["writings"]):
        found.append({**base, "name": f"repeat {number}", "summary": row["summary"], "new": row["events"]})
        kept = [event for event in row["events"] if not DEATH.search(event["text"])]
        if len(kept) < len(row["events"]):
            found.append({**base, "name": f"repeat {number} without death", "summary": row["summary"], "new": kept})
    found += [{"name": f"holdout {topic['topic_id'][:8]} w0", "subject": topic["subject"], "matter": topic["matter"], "summary": "",
               "recorded": [], "new": topic["writings"][0]} for topic in holdout]
    return [case for case in found if case["new"]]


def main() -> None:
    """Ask both questions about every case and print the probabilities."""

    *sources, out = sys.argv[1:]
    data = []
    for source in sources:
        with open(source, encoding="utf-8") as file:
            data.append(json.load(file))
    settings = LLMSettings.from_env(os.environ)
    client = LazyClient(settings, None)

    def check(case: dict) -> dict:
        """Judge one case."""

        text = render_events(case["subject"], case["matter"], case["recorded"], case["new"])
        questions = QUESTIONS if case["summary"] else QUESTIONS[:1]
        answers, usage = ask(client.get(), settings, f"{text}\nWritten summary: {case['summary']}" if case["summary"] else text, questions)
        return {"name": case["name"], **{name: round(answer.of(YES), 3) for name, answer in answers.items()}, "input_tokens": usage["input_tokens"]}

    with ThreadPoolExecutor(5) as pool:
        rows = list(pool.map(check, cases(*data)))
    for row in rows:
        print(row)
    with open(out, "w", encoding="utf-8") as file:
        json.dump(rows, file, indent=1)


main()
