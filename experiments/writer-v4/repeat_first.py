"""Write the first writing of one trial topic several times from the same evidence, to see how much the answers vary.

Usage: `python repeat_first.py <topic id> <times> <out.json>` on the scratch database `run_trial.py` filled; it is only read.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.llm_clients import build_llm_client
from trend_processor.processing.topic_writer import LLMTopicWriter, render_evidence
from trend_processor.steps.analyze_topics import load_reading

SEED = 42


def main() -> None:
    """Rebuild the evidence of the first writing, check it is the one the trial read, and write it again."""

    topic_id, times, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"], tz_aware=True)["writer_v4_trial"]
    old = db["old_topics"].find_one({"_id": {"$regex": f"^{topic_id}"}})
    first = db["topic_analyses"].find_one({"topic_id": old["_id"]}, sort=[("evaluated_at", 1)])
    clusters = sorted(db["run_clusters"].find({"run_id": first["run_id"], "decision.topic_id": old["_id"]}), key=lambda row: (-row["size"], row["label"]))
    topic = {"_id": old["_id"], "name": old["name"], "matter": None, "events": [], "analysis": None,
             "representative_document_ids": [key for row in clusters for key in row["representative_document_ids"]]}
    evidence = load_reading(db, topic, first["run_id"], first["evaluated_at"], SEED)
    if [post.document_id for post in evidence.posts] != first["read_document_ids"]:
        raise SystemExit("the evidence differs from the trial")
    settings = LLMSettings.from_env(os.environ)
    writer = LLMTopicWriter(settings, build_llm_client(settings))
    with ThreadPoolExecutor(5) as pool:
        results = list(pool.map(lambda _number: writer.write(evidence), range(times)))
    rows = [{"status": result.status, "usage": result.usage, "summary": (result.content or {}).get("summary"),
             "events": (result.content or {}).get("new_events")} for result in results]
    with open(out, "w", encoding="utf-8") as target:
        json.dump({"evidence": render_evidence(evidence), "writings": rows}, target, ensure_ascii=False, indent=1, default=str)


main()
