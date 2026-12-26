"""Export the first-writing input of 20 topics as JSON. Read-only on MongoDB; runs inside the processor container.

The output holds crawled post text, so it must stay outside the repository. Stdout is the set, stderr only counts.
"""

import hashlib
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing import topic_writer
from trend_processor.processing.llm_cache import WRITING_KIND, cache_key
from trend_processor.processing.llm_clients import _strict_json_schema
from trend_processor.steps.analyze_topics import load_evidence
from trend_processor.steps.match_topics import topic_fields
from trend_processor.storage.mongo import connect

DATABASE, SERIES = "trend_overhaul", "overhaul3-prod"
PER_GROUP = 10


def seen_topics(topics, last_run):
    """Return the topics of the decision-models experiment, by its own rule: evenly spaced over the last run's topics."""

    present = [topic for topic in topics if topic["last_run_id"] == last_run and topic.get("name")]
    return present[::max(1, len(present) // PER_GROUP)][:PER_GROUP]


def unseen_topics(topics, seen):
    """Return the first topics in hash order that are not removed, not seen, and do not repeat a chosen name."""

    names, chosen = {topic["name"].casefold() for topic in seen}, []
    seen_ids = {topic["_id"] for topic in seen}
    for topic in sorted(topics, key=lambda row: hashlib.sha256(f"writer-prompt:{row['_id']}".encode()).hexdigest()):
        if topic.get("removed") or topic["_id"] in seen_ids or topic["name"].casefold() in names:
            continue
        names.add(topic["name"].casefold())
        chosen.append(topic)
        if len(chosen) == PER_GROUP:
            break
    return chosen


def birth_case(db, topic, group):
    """Rebuild what the writer read when the topic was born and prove it against the pipeline's own answer cache.

    Raises:
        ValueError: The rebuilt input is not the one the pipeline sent.
    """

    run_id = topic["identity_run_id"]
    clusters = list(db.run_clusters.find({"run_id": run_id, "decision.topic_id": topic["_id"]}))
    fields = topic_fields(clusters)
    # No matter and no events: that is what makes it a first writing.
    blank = {"_id": topic["_id"], **{key: fields[key] for key in ("representative_document_ids", "sample_document_ids")}}
    evidence = load_evidence(db, blank, run_id)
    text = topic_writer.render_evidence(evidence)
    stored = db.llm_analysis_cache.find_one({"_id": cache_key(WRITING_KIND, topic["analysis"]["identity_key"], text)})
    if not stored or stored["result"]["identity"]["name"] != topic["name"]:
        raise ValueError(f"input of topic {topic['_id']} does not match the pipeline's first call")
    return {"id": topic["_id"], "group": group, "input": text, "posts": len(evidence.posts),
            "gemma": {key: topic[key] for key in ("subject", "matter", "name", "domain")}}


def main():
    """Print the whole set as one JSON document."""

    settings = Settings.from_env()
    with connect(settings.mongo) as client:
        db = client[DATABASE]
        runs = db.backtest_series.find_one({"name": SERIES})["run_ids"]
        topics = list(db.topics.find({"namespace": SERIES, "identity_run_id": {"$in": runs}}, {"centroid": 0, "before": 0}).sort("_id", 1))
        seen = seen_topics(topics, runs[-1])
        cases = [birth_case(db, topic, "seen") for topic in seen]
        cases += [birth_case(db, topic, "unseen") for topic in unseen_topics(topics, seen)]
    print("topics", len(topics), "exported", len(cases), file=sys.stderr)
    json.dump({"topics": cases, "instructions": topic_writer.FIRST_INSTRUCTIONS,
               "schema": _strict_json_schema(topic_writer.TopicBirth)}, sys.stdout, ensure_ascii=False)


main()
