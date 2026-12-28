"""Would a matter as wide as its name have prevented the second Premier League topic? Runs in the lab processor container, read-only."""

import json

from trend_processor.config import Settings
from trend_processor.processing import cluster_judge as J
from trend_processor.processing.llm_common import YES, LazyClient, ask
from trend_processor.processing.sampling import pick
from trend_processor.storage.mongo import connect

WIDE = "Ngoại hạng Anh 2026/27, gồm toàn bộ các vòng đấu, đội bóng, kết quả và diễn biến liên quan."
SETTINGS = Settings.from_env()
CLIENT = LazyClient(SETTINGS.llm, None)
with connect(SETTINGS.mongo) as mongo:
    db = mongo[SETTINGS.mongo.database]
    runs = db.backtest_series.find_one({"name": "v0929-prod"})["run_ids"]
    old, new = db.topics.find({"namespace": "v0929-prod", "name": "Ngoại hạng Anh 2026/27"}).sort("created_at", 1)
    seed = db.pipeline_runs.find_one({"_id": runs[-1]})["parameters"]["seed"]
    ids = [row["document_id"] for row in db.run_documents.find({"run_id": runs[-1], "topic_id": new["_id"]}, {"document_id": 1}).sort("document_id", 1)]
    sample = pick(ids, 30, seed)
    text = {row["_id"]: row["analysis_text"] for row in db.item_documents.find({"_id": {"$in": [*sample, *old["anchor_document_ids"]]}}, {"analysis_text": 1})}
    for label, matter in (("as stored", old["matter"]), ("as wide as the name", WIDE)):
        topic = J.ExistingTopic(old["_id"], old["subject"], matter, [text[key] for key in old["anchor_document_ids"] if key in text])
        answers, _ = ask(CLIENT.get(), SETTINGS.llm, J.render_cluster(J.ClusterInput(len(ids), [text[key] for key in sample if key in text], [topic])), J.questions_for([topic]))
        print(json.dumps({"matter": label, "posts": len(ids), "same_topic": round(answers["same_1"].of(YES), 3)}))
