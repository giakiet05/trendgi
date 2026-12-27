"""Write the ten trial topics again with the current code, in the order the old series wrote them.

It uses the step's own reading, writing, checking, rewriting and saving code on the scratch database given by name. Every topic starts without text, so later
writings see what the new prompt recorded, not the old timeline. The reviewer is not called.

Usage: `python run_trial.py <trial.bson> <out.json> <database>`. The first trial ran at commit d0d17ed, before the event check.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import bson
from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.event_filter import LLMEventFilter, worth_recording
from trend_processor.processing.llm_cache import AnalysisCache
from trend_processor.processing.topic_writer import BACKGROUND, OK, LLMTopicWriter
from trend_processor.steps.analyze_topics import (
    AnalyzeTopicsStep,
    load_reading,
    new_events,
    read_before,
)

MAX_CALLS = 80
MIN_PROBABILITY = 0.70
SEED = 42


def load(path: str, db) -> None:
    """Fill the scratch database from the export."""

    rows: dict[str, list[dict]] = {}
    with open(path, "rb") as source:
        for entry in bson.decode_file_iter(source):
            rows.setdefault(entry["collection"], []).append(entry["row"])
    for collection, entries in rows.items():
        db[collection].insert_many(entries)


def topic_at(db, topic: dict, run_id: str) -> dict:
    """Give the topic the clusters it had in one run, the way MATCH_TOPICS does."""

    clusters = sorted(db["run_clusters"].find({"run_id": run_id, "decision.topic_id": topic["_id"]}), key=lambda row: (-row["size"], row["label"]))
    return {**topic, "representative_document_ids": [key for row in clusters for key in row["representative_document_ids"]]}


def main() -> None:
    """Run the trial once and write every answer and its checks to `<out>.json`."""

    source, out, database = sys.argv[1:]
    settings = LLMSettings.from_env(os.environ)
    step = AnalyzeTopicsStep(None)  # Reading and saving need no settings.
    client = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)
    db = client[database]
    if db["topics"].estimated_document_count():
        raise SystemExit("the trial already ran on this database")
    load(source, db)
    step._writer, step._filter = LLMTopicWriter(settings), LLMEventFilter(settings)
    cache = AnalysisCache(None, enabled=False)
    lock, calls = Lock(), [0]
    written: dict[str, list[dict]] = {}
    ask_writer = step._writer.write

    def write(evidence):
        """Write within the call budget and keep every attempt."""

        with lock:
            if calls[0] >= MAX_CALLS:
                raise SystemExit("call budget reached")
            calls[0] += 1
        result = ask_writer(evidence)
        attempts = written.setdefault(evidence.posts[0].document_id + str(evidence.latest_day), [])
        attempts.append({"status": result.status, "summary": result.content.get("summary"), "events": result.content.get("new_events")})
        return result

    step._writer.write = write

    def rewrite(old: dict) -> list[dict]:
        """Write one topic run after run."""

        db["topics"].insert_one({"_id": old["_id"], "name": old["name"], "matter": None, "events": [], "analysis": None})
        results = []
        for past in db["old_analyses"].find({"topic_id": old["_id"]}).sort("evaluated_at", 1):
            topic = topic_at(db, db["topics"].find_one({"_id": old["_id"]}), past["run_id"])
            read, _since = read_before(db, old["_id"], past["evaluated_at"])
            evidence = load_reading(db, topic, past["run_id"], past["evaluated_at"], SEED)
            same = [post.document_id for post in evidence.posts] == [
                post.document_id for post in load_reading(db, topic, past["run_id"], past["evaluated_at"], SEED).posts]
            written.pop(evidence.posts[0].document_id + str(evidence.latest_day), None)
            draft = step._draft(evidence, cache, MIN_PROBABILITY, past["run_id"], old["_id"], fresh=False)
            result = draft.result
            fresh = [post.document_id for post in evidence.posts if post.role != BACKGROUND]
            row = {"topic_id": old["_id"], "run_id": past["run_id"], "evaluated_at": past["evaluated_at"].isoformat(), "status": result.status,
                   "reason": result.incomplete_reason, "usage": result.usage, "members": evidence.size, "posts": len(evidence.posts), "fresh": len(fresh),
                   "fresh_already_read": len(set(fresh) & read), "same_reading": same}
            if result.status == OK:
                new = new_events(evidence, result)
                recorded = worth_recording(new, draft.verdicts.verdicts if draft.verdicts else (), MIN_PROBABILITY)
                row |= {"written_events": new, "recorded_events": recorded, "missing": draft.verdicts.missing if draft.verdicts else None,
                        "rewrites": draft.rewrites, "flaws": draft.flaws, "check_failed": draft.verdicts is not None and not draft.verdicts.verdicts,
                        "attempts": written[evidence.posts[0].document_id + str(evidence.latest_day)],
                        "all_input_tokens": sum(usage["input_tokens"] for usage, _hit in draft.calls),
                        "all_output_tokens": sum(usage["output_tokens"] for usage, _hit in draft.calls)}
                row["actions"] = {audience: result.content[audience]["actions"] for audience in ("marketing", "social_management")}
                row["risk_reason"], row["summary"] = result.content["risk_reason"], result.content["summary"]
                step._save(db, topic, evidence, draft, recorded, past["reason"], past["evaluated_at"], past["run_id"], None)
            results.append(row)
            print(old["order"], past["run_id"][:13], result.status, len(fresh), draft.rewrites, draft.flaws, flush=True)
        return results

    with ThreadPoolExecutor(5) as pool:
        writings = [row for rows in pool.map(rewrite, db["old_topics"].find().sort("order", 1)) for row in rows]
    topics = [{"topic_id": old["_id"], "order": old["order"], "old_name": old["name"], "old_events": old.get("events") or [],
               "new": db["topics"].find_one({"_id": old["_id"]}, {"name": 1, "matter": 1, "events": 1})} for old in db["old_topics"].find().sort("order", 1)]
    with open(out, "w", encoding="utf-8") as target:
        json.dump({"calls": calls[0], "writings": writings, "topics": topics}, target, ensure_ascii=False, indent=1, default=str)


main()
