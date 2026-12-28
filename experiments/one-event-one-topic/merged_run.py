"""Ask the new pair question about every pair the old backtest merged. Runs in a lab container; read-only on MongoDB.

Usage in the container: python - < merged_run.py, with /tmp/merged_in.json (pairs, anchors, ident, pair) in place.
"""

import concurrent.futures as cf
import json

from trend_processor.config import Settings
from trend_processor.processing import topic_inspector as N
from trend_processor.processing.llm_common import LazyClient, ask
from trend_processor.storage.mongo import connect

DATA = json.load(open("/tmp/merged_in.json"))
SETTINGS = Settings.from_env()
CLIENT = LazyClient(SETTINGS.llm, None)
CLIENT.get()
need = {x for p in DATA["pairs"] for side in p["posts"] for x in side} | {x for ids in DATA["anchors"].values() for x in ids}
with connect(SETTINGS.mongo) as mongo:
    text = {x["_id"]: x["analysis_text"] for x in mongo[SETTINGS.mongo.database].item_documents.find({"_id": {"$in": sorted(need)}}, {"analysis_text": 1})}


def one(pair):
    """Ask about one merged pair with the posts both topics had at that run."""
    views = [N.TopicView(DATA["ident"][t]["subject"], DATA["ident"][t]["matter"], [text.get(x, "") for x in posts],
                         [text[x] for x in DATA["anchors"].get(t, []) if x in text]) for t, posts in zip((pair["keep"], pair["drop"]), pair["posts"])]
    answer, usage = ask(CLIENT.get(), SETTINGS.llm, N.render_pair(*views), [DATA["pair"]])
    return {"keep": pair["keep"], "drop": pair["drop"], "names": [DATA["ident"][t]["name"] for t in (pair["keep"], pair["drop"])],
            "a": {c["value"]: answer["pair"].of(c["value"]) for c in DATA["pair"]["choices"]}, "tokens": usage["input_tokens"]}


with cf.ThreadPoolExecutor(16) as pool:
    for row in pool.map(one, DATA["pairs"]):
        print(json.dumps(row, ensure_ascii=False), flush=True)
