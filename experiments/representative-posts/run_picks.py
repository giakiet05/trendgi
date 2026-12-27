"""Pick the representative posts of stored topics with the real call, to read them by hand or to fill a preview database.

Usage: `python run_picks.py trial <out.json>` picks for 12 random topics and writes nothing to the database, `check` does so for
12 others, never read while the prompt was being written;
`python run_picks.py fill <out.json>` picks for every topic that has content and stores the answer.
"""

from __future__ import annotations

import json
import os
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from trend_processor.config import LLMSettings, Settings
from trend_processor.processing.llm_common import OK
from trend_processor.processing.post_picker import (
    CANDIDATES_PER_PLATFORM,
    LLMPostPicker,
    choose_candidates,
    rank_members,
)
from trend_processor.processing.topic_writer import Identity
from trend_processor.steps.analyze_topics import display, load_texts
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import latest_interactions

SEED, TOPICS_READ, MIN_PLATFORMS = 42, 12, 3


def main() -> None:
    """Pick, print the token usage and save every candidate with the picks."""

    mode, out = sys.argv[1:]
    settings = Settings.from_env()
    picker = LLMPostPicker(LLMSettings.from_env(os.environ))
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        topics = list(db["topics"].find({"analysis": {"$ne": None}, "matter": {"$ne": None}, "removed": None}, projection={"centroid": 0, "before": 0}).sort("_id", 1))
        if mode in ("trial", "check"):
            wide = [topic for topic in topics if len(topic["sources"]) >= MIN_PLATFORMS]
            both = random.Random(SEED).sample(wide, TOPICS_READ)
            rest = [topic for topic in wide if topic not in both]
            topics = both if mode == "trial" else random.Random(SEED + 1).sample(rest, TOPICS_READ)

        def pick(topic: dict) -> dict:
            """Pick for one topic."""

            members = list(db["topic_assignments"].find({"topic_id": topic["_id"]}))
            interactions = latest_interactions(db[OBSERVATIONS], [row["content_item_id"] for row in members])
            ranked = {source: rows[:2 * CANDIDATES_PER_PLATFORM] for source, rows in rank_members(members, interactions).items()}
            candidates = choose_candidates(ranked, load_texts(db, [document_id for rows in ranked.values() for document_id in rows]))
            name, domain = display(topic)
            result = picker.choose(Identity(topic["subject"], topic["matter"], name, domain or "OTHER"), candidates)
            count = {row["document_id"]: interactions.get(row["content_item_id"], -1.0) for row in members}
            picks = sorted(({"document_id": candidates[position].document_id, "source": candidates[position].source, "display_title": title,
                             "position": position + 1} for position, title in result.picks), key=lambda post: -count[post["document_id"]])
            return {"topic_id": topic["_id"], "name": name, "matter": topic["matter"], "status": result.status, "usage": result.usage, "picks": picks,
                    "candidates": [{"n": n, "source": candidate.source, "interactions": count[candidate.document_id], "text": candidate.text}
                                   for n, candidate in enumerate(candidates, start=1)]}

        with ThreadPoolExecutor(5) as pool:
            rows = list(pool.map(pick, topics))
        if mode == "fill":
            for row in rows:
                if row["status"] == OK:
                    posts = [{key: post[key] for key in ("document_id", "source", "display_title")} for post in row["picks"]]
                    db["topics"].update_one({"_id": row["topic_id"]}, {"$set": {"analysis.selected_posts": posts}})
    with open(out, "w", encoding="utf-8") as file:
        json.dump(rows, file, ensure_ascii=False, indent=1)
    usage = Counter()
    for row in rows:
        usage.update(row["usage"])
    print(Counter(row["status"] for row in rows), dict(usage))


main()
