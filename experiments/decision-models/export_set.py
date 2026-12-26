"""Export the judging and writing prompts as JSON. Read-only on MongoDB; runs inside the processor container.

Reads `{content_item_id: story label}` as one JSON line on stdin and prints the set on stdout. The output holds crawled
post text, so it must stay outside the repository.
"""

import collections
import json
import sys

from pymongo import MongoClient

from trend_processor.config import Settings
from trend_processor.processing import cluster_judge, topic_writer
from trend_processor.processing.llm_clients import _strict_json_schema
from trend_processor.processing.sampling import pick
from trend_processor.steps.analyze_topics import load_evidence

DATABASE = "trend_overhaul"
JUDGED, WRITTEN = "overhaul3-regroup", "overhaul3-prod"
SEED, SAMPLE = 42, 30
MIN_CLUSTER, MIN_STORY_SHARE = 40, 0.1
TOPICS_TO_WRITE = 10
# Topic of the judged series -> story label of the benchmark; the other topics have no labelled story.
TOPIC_LABELS = {
    "Pháp xảy ra bạo loạn": "france_unrest", "BIGBANG tổ chức concert tại Hà Nội": "bigbang",
    "Cục Trẻ em lấy ý kiến hiến tạng": "organ_donation", "Apple ra mắt iPhone Duo": "iphone_duo",
    "Quán Nhà Haha ra mắt": "quan_nha_haha", "California Fitness & Yoga đóng cửa hàng loạt": "california_fitness",
    "Halloween 2026 tại Việt Nam": "halloween", "Đường lên đỉnh Olympia 2026": "olympia",
    "Mr Pips lừa đảo": "shark_binh_trial", "Binance bị hack": "binance_hack", "Bầu cử giữa kỳ Mỹ": "us_midterms",
    "Phạm nhân trốn Trại giam A2": "a2_prison_escape", "ECCO Việt Nam giải thể": "ecco",
    "Chủ tịch Quốc hội Lào thăm Việt Nam": "laos_na_visit",
}


def completed_runs(db, namespace):
    """Return the completed run IDs of a namespace, oldest first."""

    return [run["_id"] for run in db.pipeline_runs.find(
        {"parameters.topic_namespace": namespace, "status": "COMPLETED"}, {"_id": 1}).sort("evaluated_at", 1)]


def texts_of(db, ids):
    """Return `{document_id: analysis_text}`."""

    return {row["_id"]: row.get("analysis_text") or "" for row in db.item_documents.find(
        {"_id": {"$in": list(ids)}}, {"analysis_text": 1})}


def judged_clusters(db, labels):
    """Return one case per cluster with a labelled story: its prompts, the truth, and the stored Gemma answers."""

    topics = {topic["_id"]: topic for topic in db.topics.find({"namespace": JUDGED})}
    by_label = {TOPIC_LABELS[topic["name"]]: topic for topic in topics.values() if topic.get("name") in TOPIC_LABELS}
    cases = []
    for run_id in completed_runs(db, JUDGED)[3::8]:
        members, story = collections.defaultdict(list), {}
        for row in db.run_documents.find({"run_id": run_id, "cluster_label": {"$gte": 0}},
                                         {"_id": 0, "cluster_label": 1, "document_id": 1, "content_item_id": 1}):
            members[row["cluster_label"]].append(row["document_id"])
            story[row["document_id"]] = labels.get(row["content_item_id"])
        for cluster in db.run_clusters.find({"run_id": run_id}, {"label": 1, "decision": 1}).sort("label", 1):
            ids = sorted(members[cluster["label"]])
            counts = collections.Counter(story[i] for i in ids if story[i] not in (None, "noise"))
            if len(ids) < MIN_CLUSTER or not counts:
                continue
            top, posts = counts.most_common(1)[0]
            if posts / len(ids) < MIN_STORY_SHARE:
                continue
            decision = cluster.get("decision") or {}
            compared = [entry for entry in decision.get("compared", ()) if entry.get("same") is not None]
            sample = pick(ids, SAMPLE, SEED)
            anchors = {entry["topic_id"]: topics[entry["topic_id"]].get("anchor_document_ids") or [] for entry in compared}
            texts = texts_of(db, {*sample, *(i for group in anchors.values() for i in group)})
            shown = [cluster_judge.ExistingTopic(entry["topic_id"], topics[entry["topic_id"]].get("subject") or "",
                                                 topics[entry["topic_id"]].get("matter"),
                                                 [texts.get(i, "") for i in anchors[entry["topic_id"]]]) for entry in compared]
            evidence = cluster_judge.ClusterInput(len(ids), [texts.get(i, "") for i in sample], shown)
            topic = by_label.get(top)
            cases.append({
                "id": f"{run_id}:{cluster['label']}", "size": len(ids), "story": top, "share": posts / len(ids),
                "cluster_text": cluster_judge.render_cluster(evidence), "questions": cluster_judge.questions_for(len(shown)),
                "same_share": [None if (label := TOPIC_LABELS.get(topics[entry["topic_id"]]["name"])) is None
                               else counts[label] / len(ids) for entry in compared],
                "gemma": {"one_story": decision.get("one_story"), "same": [entry["same"] for entry in compared]},
                "topic": topic and {"subject": topic["subject"], "matter": topic["matter"]},
                "posts": [cluster_judge.clip_text(texts.get(i, ""), cluster_judge.POST_CHARS) for i in sample],
                "post_is_story": [story[i] == top for i in sample],
            })
    return cases


def writing_cases(db):
    """Return the first-writing prompt of evenly spaced topics that have a cluster in the last run."""

    run_id = completed_runs(db, WRITTEN)[-1]
    topics = list(db.topics.find({"namespace": WRITTEN, "last_run_id": run_id, "name": {"$ne": None}}).sort("_id", 1))
    cases = []
    for topic in topics[::max(1, len(topics) // TOPICS_TO_WRITE)][:TOPICS_TO_WRITE]:
        blank = {key: value for key, value in topic.items() if key not in ("subject", "matter")}
        evidence = load_evidence(db, blank, run_id)
        cases.append({"id": topic["_id"], "input": topic_writer.render_evidence(evidence), "posts": len(evidence.posts),
                      "has_identity": evidence.identity is not None,
                      "gemma": {key: topic.get(key) for key in ("subject", "matter", "name", "domain")}
                      | {"summary": (topic.get("analysis") or {}).get("summary")}})
    return cases


def main():
    """Print the whole set as one JSON document."""

    labels = json.loads(sys.stdin.readline())
    db = MongoClient(Settings.from_env().mongo.uri)[DATABASE]
    json.dump({"clusters": judged_clusters(db, labels), "topics": writing_cases(db),
               "instructions": topic_writer.FIRST_INSTRUCTIONS, "schema": _strict_json_schema(topic_writer.TopicBirth)},
              sys.stdout, ensure_ascii=False)


main()
