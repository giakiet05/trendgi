"""Check every stored topic against its own matter, old rule and identity against new. Runs in a lab container; read-only on MongoDB.

Usage in the container: python - < matter_run.py, with /tmp/matter_in.json (rule, ident.old, ident.new) in place.
"""

import concurrent.futures as cf
import json

from trend_processor.config import Settings
from trend_processor.processing import topic_inspector as N
from trend_processor.processing.llm_common import YES, LazyClient, ask
from trend_processor.processing.sampling import pick
from trend_processor.storage.mongo import connect

DATA = json.load(open("/tmp/matter_in.json"))
SETTINGS = Settings.from_env()
CLIENT = LazyClient(SETTINGS.llm, None)
CLIENT.get()
RULES = {"old": N.MATTER_RULE, "new": DATA["rule"]}

with connect(SETTINGS.mongo) as mongo:
    db = mongo[SETTINGS.mongo.database]
    topics = [t for t in db.topics.find({"namespace": "v0924-prod"}, {"removed": 1}) if t["_id"] in DATA["ident"]["new"]]
    posts = {}
    for topic in topics:
        ids = [x["document_id"] for x in db.topic_assignments.find({"topic_id": topic["_id"]}, {"document_id": 1}).sort("document_id", 1)]
        chosen = pick(ids, 30, 42) if ids else []
        text = {x["_id"]: x["analysis_text"] for x in db.item_documents.find({"_id": {"$in": chosen}}, {"analysis_text": 1})}
        posts[topic["_id"]] = [text[x] for x in chosen if x in text]


def one(work):
    """Return the share of posts about the matter for one topic and version."""
    topic, version = work
    who, sample = DATA["ident"][version][topic["_id"]], posts[topic["_id"]]
    evidence = N.render_matter(N.TopicView(who["subject"], who["matter"], sample)).replace(N.MATTER_RULE, RULES[version])
    answers, usage = ask(CLIENT.get(), SETTINGS.llm, evidence, N.matter_questions(len(sample)))
    return {"id": topic["_id"], "v": version, "n": len(sample), "removed": (topic.get("removed") or {}).get("reason"),
            "share": sum(a.of(YES) >= .5 for a in answers.values()) / len(sample), "tokens": usage["input_tokens"]}


with cf.ThreadPoolExecutor(16) as pool:
    for row in pool.map(one, [(t, v) for t in topics if len(posts[t["_id"]]) >= 10 for v in RULES]):
        print(json.dumps(row), flush=True)
