"""Keep the facets of large topics: their names and counts on `topics`, the facet of every post on `topic_assignments`.

A post carries `facet_id`, which is the ID of a facet or marks it as in none (`topic_facets.outside_id`). An ID that is
not one of its topic's means the post was never sorted there, so merging topics and undoing a merge need no care here.
Both collections keep what a run changed, so repeating the run starts from the state before it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from pymongo import UpdateOne
from pymongo.database import Database

from trend_processor.steps.batching import chunked
from trend_processor.storage.processing import ASSIGNMENTS, LOOKUP_BATCH, TOPICS

# Topic fields this module writes; `facets_state` also holds what a retry needs.
FACET_FIELDS = ("facets", "facets_other_size", "facets_state")


def restore_facets(db: Database, run_id: str) -> int:
    """Undo what an earlier attempt of a run wrote about facets, so the retry sees the state before it.

    Args:
        db: Processor database.
        run_id: Run being repeated.

    Returns:
        Number of topics restored.
    """

    posts = [UpdateOne({"_id": row["_id"]}, {"$unset": {"facet_run_id": "", "facet_before": "", **({} if row.get("facet_before") else {"facet_id": ""})},
                                             **({"$set": {"facet_id": row["facet_before"]}} if row.get("facet_before") else {})})
             for row in db[ASSIGNMENTS].find({"facet_run_id": run_id}, projection={"facet_before": 1})]
    for chunk in chunked(posts, LOOKUP_BATCH):
        db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
    topics = []
    for row in db[TOPICS].find({"facets_state.run_id": run_id}, projection={"facets_state.before": 1}):
        before = row["facets_state"].get("before") or {}
        gone = {name: "" for name in FACET_FIELDS if name not in before}
        topics.append(UpdateOne({"_id": row["_id"]}, {**({"$set": before} if before else {}), **({"$unset": gone} if gone else {})}))
    if topics:
        db[TOPICS].bulk_write(topics, ordered=False)
    return len(topics)


def topic_posts(db: Database, topic_id: str) -> list[dict]:
    """Return every post of a topic, whatever run placed it, oldest first."""

    return list(db[ASSIGNMENTS].find({"topic_id": topic_id}, projection={
        "document_id": 1, "content_item_id": 1, "source": 1, "published_at": 1, "facet_id": 1}).sort([("published_at", 1), ("document_id", 1)]))


def topic_sizes(db: Database, topic_ids: Sequence[str]) -> dict[str, int]:
    """Return how many posts each topic holds; topics without any are absent."""

    sizes: dict[str, int] = {}
    for chunk in chunked(list(topic_ids), LOOKUP_BATCH):
        for row in db[ASSIGNMENTS].aggregate([{"$match": {"topic_id": {"$in": list(chunk)}}}, {"$group": {"_id": "$topic_id", "posts": {"$sum": 1}}}]):
            sizes[row["_id"]] = row["posts"]
    return sizes


def save_facets(db: Database, topic: Mapping, posts: Sequence[Mapping], moved: Mapping[str, str], facets: Sequence[Mapping], other_size: int,
                state: Mapping, run_id: str) -> None:
    """Store the facets of one topic and where its posts went.

    Args:
        db: Processor database, already restored with `restore_facets`.
        topic: Topic as read before the change.
        posts: Its posts, from `topic_posts`.
        moved: New `facet_id` per document ID; only posts whose place changed.
        facets: Facets with their counts.
        other_size: Posts about the topic but in none of its facets.
        state: Bookkeeping kept for the next run.
        run_id: Current run.
    """

    operations = [UpdateOne({"_id": post["_id"]}, {"$set": {"facet_id": moved[post["document_id"]], "facet_run_id": run_id,
                                                            "facet_before": post.get("facet_id")}}) for post in posts if post["document_id"] in moved]
    for chunk in chunked(operations, LOOKUP_BATCH):
        db[ASSIGNMENTS].bulk_write(chunk, ordered=False)
    before = {name: topic[name] for name in FACET_FIELDS if name in topic}
    if "facets_state" in before:
        # One step back is enough; keeping the whole chain would grow with every run.
        before["facets_state"] = {key: value for key, value in before["facets_state"].items() if key != "before"}
    db[TOPICS].update_one({"_id": topic["_id"]}, {"$set": {
        "facets": [dict(facet) for facet in facets], "facets_other_size": other_size, "facets_state": {**state, "run_id": run_id, "before": before}}})
