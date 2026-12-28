"""Ask the new pair and cluster questions about stored backtest topics. Runs in a lab container with the older code; read-only on MongoDB.

Usage in the container: python - pairs|clusters < judge_run.py, with /tmp/judge_in.json in place.
"""

import concurrent.futures as cf
import json
import sys

import numpy as np

from trend_processor.config import Settings
from trend_processor.processing import cluster_judge as J, topic_inspector as N
from trend_processor.processing.embedding import from_binary
from trend_processor.processing.llm_common import YES, LazyClient, ask
from trend_processor.processing.sampling import pick
from trend_processor.storage.mongo import connect

DATA = json.load(open("/tmp/judge_in.json"))
SETTINGS = Settings.from_env()
CLIENT = LazyClient(SETTINGS.llm, None)
CLIENT.get()


def pairs(db) -> None:
    """Ask about every two distinct topics alike from 0.70 on, the same 117 pairs as the merge-memory trial."""

    ident = DATA["ident"]["new"]
    topics = [t for t in db.topics.find({"namespace": "v0924-prod"}, {"centroid": 1, "sample_document_ids": 1, "removed": 1})
              if (t.get("removed") or {}).get("reason") != "DUPLICATE" and t["_id"] in ident]
    clusters = [c for run in DATA["runs"][::3] for c in db.run_clusters.find({"run_id": run}, {"centroid": 1, "size": 1})]
    need = {x for t in topics for x in [*t["sample_document_ids"][:10], *DATA["anchors"].get(t["_id"], [])]}
    text = {x["_id"]: x["analysis_text"] for x in db.item_documents.find({"_id": {"$in": sorted(need)}}, {"analysis_text": 1})}
    weight = np.array([c["size"] for c in clusters], float)
    mean = (np.stack([from_binary(bytes(c["centroid"])) for c in clusters]) * weight[:, None]).sum(0) / weight.sum()
    vectors = np.stack([from_binary(bytes(t["centroid"])) for t in topics]) - mean
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    alike = vectors @ vectors.T
    found = [(float(alike[i, j]), topics[i], topics[j]) for i in range(len(topics)) for j in range(i) if alike[i, j] >= .70]

    def view(topic):
        """Show a topic the way the pipeline does, with its new identity."""
        who = ident[topic["_id"]]
        return N.TopicView(who["subject"], who["matter"], [text.get(x, "") for x in topic["sample_document_ids"][:10]],
                           [text[x] for x in DATA["anchors"].get(topic["_id"], []) if x in text])

    def one(pair):
        """Ask about one pair."""
        answer, usage = ask(CLIENT.get(), SETTINGS.llm, N.render_pair(view(pair[1]), view(pair[2])), [DATA["pair"]])
        return {"sim": round(pair[0], 3), "a": {c["value"]: answer["pair"].of(c["value"]) for c in DATA["pair"]["choices"]},
                "ids": [pair[1]["_id"], pair[2]["_id"]], "tokens": usage["input_tokens"]}

    with cf.ThreadPoolExecutor(16) as pool:
        for row in pool.map(one, found):
            print(json.dumps(row), flush=True)


def clusters(db) -> None:
    """Judge stored clusters twice: old wording with old identities, new wording with new ones."""

    seed = db.pipeline_runs.find_one({"_id": DATA["runs"][-1]})["parameters"]["seed"]
    for job in DATA["jobs"]:
        ids = [x["document_id"] for x in db.run_documents.find({"run_id": DATA["runs"][job["run"]], "$or": [{"regroup_label": job["label"]}, {"cluster_label": job["label"]}],
                                                                "excluded_reason": None}, {"document_id": 1}).sort("document_id", 1)]
        job["n"], job["sample"] = len(ids), pick(ids, 30, seed)
    need = {x for job in DATA["jobs"] for x in job["sample"]} | {x for ids in DATA["anchors"].values() for x in ids}
    text = {x["_id"]: x["analysis_text"] for x in db.item_documents.find({"_id": {"$in": sorted(need)}}, {"analysis_text": 1})}

    def one(work):
        """Judge one cluster with one version."""
        job, version = work
        topics = []
        for candidate in job["cand"]:
            who = DATA["ident"][version][candidate["base"]]
            topics.append(J.ExistingTopic(candidate["id"], who["subject"], who["matter"], [text[x] for x in DATA["anchors"].get(candidate["base"], []) if x in text]))
        questions = J.questions_for(len(topics)) if version == "old" else DATA["cluster"][str(len(topics))]
        try:
            answer, usage = ask(CLIENT.get(), SETTINGS.llm, J.render_cluster(J.ClusterInput(job["n"], [text.get(x, "") for x in job["sample"]], topics)), questions)
        except Exception as error:
            return {"key": job["key"], "v": version, "error": repr(error)[:200]}
        return {"key": job["key"], "v": version, "kind": {c["value"]: answer["kind"].of(c["value"]) for c in questions[0]["choices"]} if "choices" in questions[0] else None,
                "one": min(1, sum(answer["kind"].of(k) for k in J.STORY_KINDS)),
                "same": {t.topic_id: answer[f"same_{n}"].of(YES) for n, t in enumerate(topics, 1)}, "tokens": usage["input_tokens"]}

    with cf.ThreadPoolExecutor(20) as pool:
        for row in pool.map(one, [(job, version) for job in DATA["jobs"] for version in ("old", "new")]):
            print(json.dumps(row), flush=True)


with connect(SETTINGS.mongo) as mongo:
    {"pairs": pairs, "clusters": clusters}[sys.argv[1]](mongo[SETTINGS.mongo.database])
