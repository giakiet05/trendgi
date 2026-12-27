"""Repeat the rewriting of every writing a chain run rewrote, starting from the same first answer.

Usage: `python repair_flagged.py <chain.json> <out.json> <database>`; the database `run_trial.py` filled is only read. The
first answer is played back, so this shows what the real writer and judge do after it.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime

from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.event_filter import LLMEventFilter
from trend_processor.processing.llm_cache import AnalysisCache
from trend_processor.processing.topic_writer import OK, LLMTopicWriter, Writing
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep, load_reading

MIN_PROBABILITY, SEED = 0.70, 42


def main() -> None:
    """Replay each case and print every attempt."""

    source, out, database = sys.argv[1:]
    with open(source, encoding="utf-8") as file:
        rows = [row for row in json.load(file)["writings"] if row.get("rewrites")]
    settings = LLMSettings.from_env(os.environ)
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)[database]
    step = AnalyzeTopicsStep(None)
    results = []
    for row in rows:
        at = datetime.fromisoformat(row["evaluated_at"])
        earlier = [past["run_id"] for past in db["topic_analyses"].find({"topic_id": row["topic_id"], "evaluated_at": {"$lt": at}})]
        topic = db["topics"].find_one({"_id": row["topic_id"]})
        clusters = sorted(db["run_clusters"].find({"run_id": row["run_id"], "decision.topic_id": topic["_id"]}), key=lambda entry: (-entry["size"], entry["label"]))
        topic |= {"representative_document_ids": [key for entry in clusters for key in entry["representative_document_ids"]],
                  "events": [event for event in topic["events"] if event["first_seen_run_id"] in earlier]}
        evidence = load_reading(db, topic, row["run_id"], at, SEED)
        writer, first, attempts, checks = LLMTopicWriter(settings), row["attempts"][0], [], []
        advice = {name: {"actions": actions} for name, actions in row["actions"].items()}
        played = Writing(OK, content={"summary": first["summary"], "new_events": first["events"], **advice}, usage=row["usage"])
        judge = LLMEventFilter(settings)
        ask_writer, ask_judge = writer.write, judge.check

        def write(entry, played=played, attempts=attempts, ask_writer=ask_writer):
            """Play the first answer back, then ask the real writer."""

            result = ask_writer(entry) if attempts else played
            attempts.append({"summary": result.content.get("summary"), "events": result.content.get("new_events")})
            return result

        def check(*call, checks=checks, ask_judge=ask_judge):
            """Ask the real judge and keep its answer."""

            answer = ask_judge(*call)
            checks.append(round(answer.missing, 3))
            return answer

        writer.write, judge.check = write, check
        step._writer, step._filter = writer, judge
        draft = step._draft(evidence, AnalysisCache(None, enabled=False), MIN_PROBABILITY, row["run_id"], row["topic_id"], fresh=False)
        kept = next(number for number, attempt in enumerate(attempts) if attempt["events"] == draft.result.content["new_events"])
        results.append({"topic_id": row["topic_id"], "evaluated_at": row["evaluated_at"], "checks": checks, "kept": kept, "flaws": draft.flaws, "attempts": attempts})
        print(row["topic_id"][:8], row["evaluated_at"], "posts", len(evidence.posts), "checks", checks, "kept", kept, draft.flaws, flush=True)
    with open(out, "w", encoding="utf-8") as file:
        json.dump(results, file, ensure_ascii=False, indent=1, default=str)


main()
