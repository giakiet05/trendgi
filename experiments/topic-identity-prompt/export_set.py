"""Export the first-writing input of every topic of one backtest series. Read-only; runs inside the processor container.

The output holds crawled post text, so it must stay outside the repository.
"""

import hashlib
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing import topic_writer
from trend_processor.steps.analyze_topics import load_evidence
from trend_processor.steps.match_topics import topic_fields
from trend_processor.storage.mongo import connect

SERIES = "v0924-prod"


def families(topics, checks):
    """Group topics that the pipeline merged: one family is one story.

    Args:
        topics: Topics by ID.
        checks: Pair checks with outcome `MERGED`.

    Returns:
        Family ID (the smallest topic ID in it) by topic ID.
    """

    parent = {topic_id: topic_id for topic_id in topics}

    def root(topic_id):
        """Follow parents to the representative of one family."""

        while parent[topic_id] != topic_id:
            topic_id = parent[topic_id]
        return topic_id

    for check in checks:
        a, b = check["topic_id"], check["other_topic_id"]
        if a in parent and b in parent:
            first, second = sorted((root(a), root(b)))
            parent[second] = first
    return {topic_id: root(topic_id) for topic_id in topics}


def main():
    """Print every case; families are split in half by hash, so no story is in both halves."""

    settings = Settings.from_env()
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        topics = {topic["_id"]: topic for topic in db.topics.find(
            {"namespace": SERIES, "identity_run_id": {"$ne": None}}, {"centroid": 0, "before": 0}).sort("_id", 1)}
        family = families(topics, db.topic_checks.find({"namespace": SERIES, "kind": "PAIR", "outcome": "MERGED"}))
        cases = []
        for topic_id, topic in topics.items():
            run_id = topic["identity_run_id"]
            fields = topic_fields(list(db.run_clusters.find({"run_id": run_id, "decision.topic_id": topic_id})))
            blank = {"_id": topic_id, **{key: fields[key] for key in ("representative_document_ids", "sample_document_ids")}}
            evidence = load_evidence(db, blank, run_id)
            split = "dev" if int(hashlib.sha256(f"identity-prompt:{family[topic_id]}".encode()).hexdigest(), 16) % 2 else "test"
            cases.append({"id": topic_id, "family": family[topic_id], "split": split, "born": topic["created_at"].isoformat(),
                          "removed": (topic.get("removed") or {}).get("reason"), "input": topic_writer.render_evidence(evidence),
                          "stored": {key: topic[key] for key in ("subject", "matter", "name", "domain")}})
    print("topics", len(cases), "families", len({case["family"] for case in cases}), file=sys.stderr)
    json.dump({"topics": cases}, sys.stdout, ensure_ascii=False)


main()
