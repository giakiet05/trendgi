"""Freeze the inputs of the part summaries at several days, so every reasoning level reads the same posts. Read-only on MongoDB.

Usage in a lab container: python build_parts.py facets.json 2026-12-08 2026-12-11 latest > parts.json
Posts are chosen like in `steps/facets.py`. Input and output hold post texts, so they stay outside the repository.
"""

import collections
import datetime
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing.topic_facets import SUMMARY_POST_CHARS, clip_text
from trend_processor.processing.timeline import DISPLAY_TZ
from trend_processor.steps.facets import NEWEST_READ, POPULAR_READ
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import latest_interactions

MIN_POSTS = 10


def main() -> None:
    """Print one job per topic and day, with the posts each part would show."""

    topics, days, settings = json.load(open(sys.argv[1])), sys.argv[2:], Settings.from_env()
    jobs, seen = [], set()
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        for topic in topics:
            stored = {row["_id"]: row for row in db.item_documents.find({"_id": {"$in": list(topic["places"])}}, {"published_at": 1, "content_item_id": 1, "analysis_text": 1})}
            local = {key: row["published_at"].astimezone(DISPLAY_TZ).date().isoformat() for key, row in stored.items()}
            for day in days:
                rows = {key: row for key, row in stored.items() if day == "latest" or local[key] <= day}
                if not rows:
                    continue
                newest = max(row["published_at"] for row in rows.values())
                held = collections.defaultdict(list)
                for key in sorted(rows, key=lambda key: (rows[key]["published_at"], key)):
                    held[topic["places"][key]].append(key)
                parts = []
                for number, facet in enumerate(topic["facets"], start=1):
                    ids = held[f"PART_{number}"]
                    if len(ids) < MIN_POSTS:
                        continue
                    fresh = [key for key in ids if rows[key]["published_at"] > newest - datetime.timedelta(days=1)]
                    score = latest_interactions(db[OBSERVATIONS], [rows[key]["content_item_id"] for key in fresh], newest) if fresh else {}
                    popular = sorted(fresh, key=lambda key: (-score.get(rows[key]["content_item_id"], -1.0), key))[:POPULAR_READ]
                    chosen = list(dict.fromkeys([*ids[:-NEWEST_READ - 1:-1], *popular]))
                    if (topic["subject"], number, tuple(chosen)) in seen:  # A quiet part shows the same posts on a later day.
                        continue
                    seen.add((topic["subject"], number, tuple(chosen)))
                    parts.append({"name": facet["name"], "description": facet["description"],
                                  "posts": [[local[key], clip_text(rows[key]["analysis_text"], SUMMARY_POST_CHARS)] for key in chosen]})
                if parts:
                    jobs.append({"key": f"{topic['subject']} | {day}", "subject": topic["subject"], "matter": topic["matter"],
                                 "latest_day": newest.astimezone(DISPLAY_TZ).date().isoformat(), "parts": parts})
    json.dump(jobs, sys.stdout, ensure_ascii=False)


main()
