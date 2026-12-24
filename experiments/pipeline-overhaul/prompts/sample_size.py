"""Ask the cluster question with 30, 20 and 15 sample posts; run inside the processor image.

    python sample_size.py CASES.jsonl OUT.jsonl

A case has `id` and `members`. The posts are read from MongoDB; the output holds one line of scores per question.
"""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from pymongo import MongoClient
from trend_processor.config import LLMSettings
from trend_processor.processing.cluster_judge import ClusterInput, LLMClusterJudge
from trend_processor.processing.sampling import pick

SIZES = (15, 20, 30)
SEED = 42
WORKERS = 48


def main() -> None:
    """Judge every case at every sample size."""

    cases = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    wanted = sorted({member for case in cases for member in pick(case["members"], max(SIZES), SEED)})
    texts = {row["_id"]: row["analysis_text"] for row in db.item_documents.find({"_id": {"$in": wanted}}, {"analysis_text": 1})}
    judge = LLMClusterJudge(LLMSettings.from_env({**os.environ, "LLM_CACHE": "false"}))

    output, lock = Path(sys.argv[2]), Lock()
    done = {(row["id"], row["posts"]) for row in map(json.loads, output.read_text().splitlines())} if output.exists() else set()
    work = [(case, size) for size in SIZES for case in cases if (case["id"], size) not in done]

    def one(entry: tuple[dict, int]) -> None:
        """Judge one cluster at one size and store the answer at once, so a stopped run continues where it was."""

        case, size = entry
        posts = [texts.get(member, "") for member in pick(case["members"], size, SEED)]
        try:
            result = judge.judge(ClusterInput(len(case["members"]), posts))
        except Exception as error:
            print("failed", case["id"], size, type(error).__name__, flush=True)
            return
        row = {"id": case["id"], "size": len(case["members"]), "posts": size, "one": round(result.verdict.one_story, 4),
               "ads": round(result.verdict.advertising, 4), "tokens": result.usage["input_tokens"]}
        with lock, output.open("a") as handle:
            handle.write(json.dumps(row) + "\n")

    started = time.time()
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, work))
    print(len(work), "questions", len(texts), "texts", round(time.time() - started), "s")


if __name__ == "__main__":
    main()
