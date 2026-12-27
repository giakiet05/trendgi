"""Read-only fetch of what code alone can see for the judged posts: embedding and topic in the previous run.

Usage: (echo "WANT = $(cat want-signals.json)"; cat fetch_code_signals.py) | ssh homeserver python3 - > signals.jsonl
"""
import json
import random
import time
import urllib.parse
import urllib.request

BASE = "https://mongo-ui.giakiet.io.vn/db/trend_detection/expArr/"


def get(collection, query):
    """Return the documents of one collection query."""
    url = BASE + collection + "?" + urllib.parse.urlencode({"query": json.dumps(query)})
    for attempt in range(3):  # The UI sometimes answers with an empty body.
        time.sleep(0.1 + attempt)
        body = urllib.request.urlopen(url, timeout=15).read()
        if body:
            return json.loads(body)
    raise RuntimeError(f"empty reply from {collection}")


for case, before, after, label, size, key, docs in WANT:  # noqa: F821 - prepended by the caller
    known = docs is not None
    if not known:  # Repeat the seeded draw of fetch_random.py, which did not store the IDs.
        top = min(256, max(1, round(256 * 60 / size)))
        high = f"{after}:{top:02x}" if top < 256 else f"{after}:g"
        rows = get("run_documents", {"_id": {"$gte": after + ":0", "$lt": high}, "cluster_label": label})
        docs = [r["document_id"] for r in random.Random(11).sample(rows, min(30, len(rows)))]
    previous = {r["document_id"]: r["topic_id"] for r in get("topic_assignments", {"run_id": before, "document_id": {"$in": docs}})}
    seen = {r["document_id"]: r["cluster_label"] for r in get("run_documents", {"_id": {"$in": [f"{before}:{d}" for d in docs]}})}
    vectors = {r["document_id"]: r["vector"] for r in get("document_embeddings", {"_id": {"$in": [f"{d}:{key}" for d in docs]}})}
    texts = {r["_id"]: (r.get("analysis_text") or "")[:400] for r in ([] if known else get("item_documents", {"_id": {"$in": docs}}))}
    print(json.dumps({"id": case, "posts": [{"id": d, "topic": previous.get(d), "old_label": seen.get(d), "vector": vectors.get(d), "text": texts.get(d)} for d in docs]}, ensure_ascii=False), flush=True)
