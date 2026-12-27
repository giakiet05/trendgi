"""Ask the topic check about every topic of a finished series in its first runs; run inside the processor image.

    python first_check.py SERIES OUT.jsonl

Shows what checking a topic in the run that creates it would have said, at several sample sizes. The output holds
topic IDs, names and scores only.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.sampling import pick
from trend_processor.processing.topic_inspector import LLMTopicInspector, TopicView

SIZES = (15, 20, 30)
SEED = 42
FIRST_RUNS = 1
# Topics known to be mixed are followed for longer.
DOUBTED, DOUBTED_RUNS = re.compile("binance|kane", re.IGNORECASE), 5
WORKERS = 24


def main() -> None:
    """Check each topic at every sample size and append one line per answer."""

    series, output = sys.argv[1], Path(sys.argv[2])
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    topics = list(db.topics.find({"namespace": series, "matter": {"$ne": None}}, {"name": 1, "subject": 1, "matter": 1}))
    done = {(row["topic_id"], row["order"], row["posts"]) for row in map(json.loads, output.read_text().splitlines())} if output.exists() else set()
    work, wanted = [], set()
    for topic in topics:
        limit = DOUBTED_RUNS if DOUBTED.search(topic["name"]) else FIRST_RUNS
        runs = list(db.topic_observations.find({"topic_id": topic["_id"]}, {"run_id": 1, "observed_at": 1}).sort("observed_at", 1).limit(limit))
        for order, run in enumerate(runs):
            members = [row["document_id"] for row in db.run_documents.find({"run_id": run["run_id"], "topic_id": topic["_id"]},
                                                                           {"document_id": 1}).sort("document_id", 1)]
            if len(members) < 10:
                continue
            for size in SIZES:
                if (topic["_id"], order, size) not in done:
                    sample = pick(members, size, SEED)
                    wanted.update(sample)
                    work.append((topic, order, run["observed_at"], members, size, sample))
    texts = {row["_id"]: row["analysis_text"] for row in db.item_documents.find({"_id": {"$in": sorted(wanted)}}, {"analysis_text": 1})}
    inspector, lock = LLMTopicInspector(LLMSettings.from_env({**os.environ, "LLM_CACHE": "false"})), Lock()
    failures: dict[str, int] = defaultdict(int)

    def one(entry: tuple) -> None:
        """Ask one question and store the answer at once."""

        topic, order, moment, members, size, sample = entry
        try:
            result = inspector.matter(TopicView(topic["subject"], topic["matter"], [texts.get(member, "") for member in sample]))
        except Exception as error:
            with lock:
                failures[type(error).__name__] += 1
            return
        row = {"topic_id": topic["_id"], "name": topic["name"], "order": order, "at": moment.isoformat(), "size": len(members), "posts": size,
               "p": {key: round(value, 4) for key, value in result.probabilities.items()}, "tokens": result.usage["input_tokens"]}
        with lock, output.open("a") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    started = time.time()
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, work))
    print(len(topics), "topics", len(work), "questions", round(time.time() - started), "s", dict(failures))


if __name__ == "__main__":
    main()
