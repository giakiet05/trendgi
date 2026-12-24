"""Ask the cluster judge about the hot clusters found in leftover posts, without writing anything to the database.

Two phases, so no GPU waits for the clustering:
    python judge_leftovers.py prepare OUT.json SERIES:RUN,RUN,... [SERIES:RUN,...]
    python judge_leftovers.py ask OUT.json ANSWERS.json
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone

from regroup_leftovers import database, leftovers

from trend_processor.config import Settings
from trend_processor.processing.cluster_judge import ClusterInput, LLMClusterJudge
from trend_processor.processing.matching import decide_with_llm
from trend_processor.processing.regroup import cluster_leftovers, is_hot
from trend_processor.processing.sampling import pick
from trend_processor.storage.processing import EligibleDocument
from trend_processor.worker.schemas import ProcessingParameters


def prepare(out, tasks):
    """Cluster the leftovers of each run and save the sampled texts of the hot clusters."""

    db, params, saved = database(), ProcessingParameters(), []
    for task in tasks:
        series, runs = task.split(":")
        ids = db.backtest_series.find_one({"name": series})["run_ids"]
        for number in map(int, runs.split(",")):
            rows, vectors, at = leftovers(db, ids[number - 1])
            at = at.replace(tzinfo=timezone.utc)
            posts = [EligibleDocument(r["document_id"], r["content_item_id"], r["source"], r["published_at"], "", r["channel"]) for r in rows]
            for found in cluster_leftovers(vectors, params).clusters:
                members = [posts[i] for i in found.members]
                if not is_hot(members, at, params.trend):
                    continue
                sample = pick([m.id for m in members], params.matching.llm_sample_posts, params.seed)
                texts = {d["_id"]: d["analysis_text"] for d in db.item_documents.find({"_id": {"$in": sample}}, {"analysis_text": 1})}
                saved.append({"series": series, "run": number, "size": len(members), "posts": [texts.get(i, "") for i in sample],
                              "central": [db.item_documents.find_one({"_id": posts[i].id})["analysis_text"][:140] for i in found.representative[:4]]})
            print(series, number, len(rows), len(saved), flush=True)
    json.dump(saved, open(out, "w"), ensure_ascii=False)


def ask(source, out):
    """Judge every saved cluster and store the decision."""

    settings, clusters = Settings.from_env(), json.load(open(source))
    judge, rules = LLMClusterJudge(settings.llm), ProcessingParameters().matching

    def one(cluster):
        """Judge one cluster; a failed call is stored as such."""

        try:
            verdict = judge.judge(ClusterInput(cluster["size"], cluster["posts"], [])).verdict
        except Exception as error:
            return {"action": "FAILED", "error": repr(error)[:200]}
        decision = decide_with_llm(verdict, [], "new", rules)
        return {"action": decision.action, "reason": decision.reason, "one_story": verdict.one_story, "advertising": verdict.advertising}

    with ThreadPoolExecutor(settings.llm.concurrency) as pool:
        answers = [{**{k: c[k] for k in ("series", "run", "size", "central")}, **a} for c, a in zip(clusters, pool.map(one, clusters), strict=True)]
    json.dump(answers, open(out, "w"), ensure_ascii=False)


if __name__ == "__main__":
    prepare(sys.argv[2], sys.argv[3:]) if sys.argv[1] == "prepare" else ask(sys.argv[2], sys.argv[3])
