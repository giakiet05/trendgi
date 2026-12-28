"""Judge the clusters of jobs.json with the prompts of the source tree. Runs in a lab container; read-only on MongoDB.

Usage in the container, with the source tree first on PYTHONPATH: python run.py /tmp/jobs.json > answers.jsonl
"""

import concurrent.futures
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing import cluster_judge
from trend_processor.processing.sampling import pick
from trend_processor.storage.mongo import connect

JOBS = json.load(open(sys.argv[1]))
SETTINGS = Settings.from_env()


def main() -> None:
    """Print one line of probabilities per cluster."""

    seeds = {}
    with connect(SETTINGS.mongo) as client:
        db = client[SETTINGS.mongo.database]
        for job in JOBS:
            if "sample" in job:
                continue
            run = job["run_id"]
            if run not in seeds:
                seeds[run] = db.pipeline_runs.find_one({"_id": run})["parameters"]["seed"]
            ids = [row["document_id"] for row in db.run_documents.find(
                {"run_id": run, "$or": [{"regroup_label": job["label"]}, {"cluster_label": job["label"]}], "excluded_reason": None},
                {"document_id": 1}).sort("document_id", 1)]
            job["size"], job["sample"] = len(ids), pick(ids, 30, seeds[run])
        need = {key for job in JOBS for key in job["sample"]} | {key for job in JOBS for topic in job["topics"] for key in topic["anchors"]}
        text = {row["_id"]: row["analysis_text"] for row in db.item_documents.find({"_id": {"$in": sorted(need)}}, {"analysis_text": 1})}
    judge = cluster_judge.LLMClusterJudge(SETTINGS.llm)

    def one(job: dict) -> dict:
        """Judge one cluster."""

        topics = [cluster_judge.ExistingTopic(topic["id"], topic["subject"], topic["matter"], [text[key] for key in topic["anchors"] if key in text],
                                              topic["merged"]) for topic in job["topics"]]
        found = [text[key] for key in job["sample"] if key in text]
        result = judge.judge(cluster_judge.ClusterInput(job["size"], found, topics))
        verdict = result.verdict
        return {"key": job["key"], "size": job["size"], "read": len(found), "tokens": result.usage["input_tokens"], "sample": job["sample"][:8],
                **({"one": verdict.one_story, "ad": verdict.advertising, "same": dict(verdict.same)} if verdict else {"refused": True})}

    print("prompt", cluster_judge.PROMPT_VERSION, cluster_judge.__file__, "documents", len(text), "of", len(need), file=sys.stderr)
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        for row in pool.map(one, JOBS):
            print(json.dumps(row), flush=True)


main()
