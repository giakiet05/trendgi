"""Summarize the parts of already divided topics with the prompt of the source tree. Runs in a lab container; read-only on MongoDB.

Usage in the container: python summaries.py /tmp/facets.json [last day, as 2026-12-08] > summaries.jsonl
`facets.json` holds the topics of the topic-facets trial with their sorted posts, so it and the output stay outside the repository.
"""

import collections
import concurrent.futures
import datetime
import json
import sys

from trend_processor.config import Settings
from trend_processor.processing import topic_facets
from trend_processor.processing.timeline import DISPLAY_TZ
from trend_processor.steps.facets import NEWEST_READ, POPULAR_READ
from trend_processor.storage.mongo import OBSERVATIONS, connect
from trend_processor.storage.observations import latest_interactions

MIN_POSTS = 10


def main() -> None:
    """Print, per topic, every part with the posts read and the summary written."""

    topics, settings = json.load(open(sys.argv[1])), Settings.from_env()
    analyst = topic_facets.LLMFacetAnalyst(settings.llm)
    jobs = []
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        for topic in topics:
            rows = {row["_id"]: row for row in db.item_documents.find({"_id": {"$in": list(topic["places"])}}, {"published_at": 1, "content_item_id": 1, "analysis_text": 1})}
            if not rows:
                print("no posts in this database:", topic["subject"], file=sys.stderr)
                continue
            if len(sys.argv) > 2:  # Stands for an earlier run, which reads other posts of the same parts.
                rows = {key: row for key, row in rows.items() if row["published_at"].astimezone(DISPLAY_TZ).date().isoformat() <= sys.argv[2]}
            if not rows:
                continue
            newest = max(row["published_at"] for row in rows.values())
            held = collections.defaultdict(list)
            for key in sorted(rows, key=lambda key: (rows[key]["published_at"], key)):
                held[topic["places"][key]].append(key)
            shown = []
            for number, facet in enumerate(topic["facets"], start=1):
                ids = held[f"PART_{number}"]
                if len(ids) < MIN_POSTS:
                    continue
                fresh = [key for key in ids if rows[key]["published_at"] > newest - datetime.timedelta(days=1)]
                score = latest_interactions(db[OBSERVATIONS], [rows[key]["content_item_id"] for key in fresh], newest) if fresh else {}
                popular = sorted(fresh, key=lambda key: (-score.get(rows[key]["content_item_id"], -1.0), key))[:POPULAR_READ]
                chosen = dict.fromkeys([*ids[:-NEWEST_READ - 1:-1], *popular])
                shown.append((topic_facets.FacetName(facet["name"], facet["description"]), [(rows[key]["published_at"].astimezone(DISPLAY_TZ).date().isoformat(), rows[key]["analysis_text"]) for key in chosen]))
            jobs.append((topic, topic_facets.SummaryInput(topic["subject"], topic["matter"], newest.astimezone(DISPLAY_TZ).date().isoformat(), shown)))

    def one(job: tuple) -> dict:
        """Summarize the parts of one topic."""

        topic, item = job
        result = analyst.summarize(item)
        return {"topic": topic["subject"], "day": item.latest_day, "status": result.status, "usage": result.usage,
                "parts": [{"name": facet.name, "summary": result.summaries.get(n), "posts": [f"[{day}] {topic_facets.clip_text(post, topic_facets.SUMMARY_POST_CHARS)}" for day, post in posts]}
                          for n, (facet, posts) in enumerate(item.facets)]}

    print(topic_facets.SUMMARY_PROMPT_VERSION, settings.llm.resolved_response_model, settings.llm.reasoning_effort, file=sys.stderr)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for row in pool.map(one, jobs):
            print(json.dumps(row, ensure_ascii=False), flush=True)


main()
