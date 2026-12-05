"""Restore the on-story content of trends whose `trends.analysis` was overwritten by an off-story analysis (ADR-0044).

Before ADR-0044, a `DRIFTED`/`ABSORBED` analysis replaced the trend's summary, entities and guidance with another
event's content while the title stayed frozen (production trend `697ccf96`, 2026-12-04: Thân Nhơn title, Sơn La
summary). This one-off repair applies the same `keep_story_content` rule to stored trends: the latest on-story record
in `trend_analyses` provides the content, the current verdict and run stay. `trend_analyses` does not keep
recommendations, guidance or probability maps, so those become empty rather than showing the other event's.

Dry run by default; `--apply` writes. Every changed trend's previous `analysis` is printed as JSON first so the
change can be reverted by hand.

Usage (inside the processor container):
    python repair_off_story_content.py [--apply]
"""

from __future__ import annotations

import argparse
import json
import logging
import os

from pymongo import MongoClient

from trend_processor.processing.trend_analysis import OFF_STORY_LEVELS
from trend_processor.steps.analyze_trends import keep_story_content

logger = logging.getLogger("repair_off_story_content")


def on_story_content(db, trend: dict) -> dict | None:
    """Return the latest on-story analysis record of a trend before its current analysis, shaped as `trends.analysis`.

    Args:
        db: Processor database.
        trend: Trend document with `analysis`.

    Returns:
        Content fields usable as the `previous` analysis of `keep_story_content`, or None when no record qualifies.
    """

    current_run = trend["analysis"].get("analyzed_run_id")
    record = db.trend_analyses.find_one(
        {"trend_id": trend["_id"], "run_id": {"$ne": current_run}, "on_story": {"$nin": sorted(OFF_STORY_LEVELS)},
         "description_status": "OK", "summary": {"$ne": None}},
        sort=[("evaluated_at", -1)])
    if record is None:
        return None
    return {"title": record.get("title"), "summary": record.get("summary"), "key_events": record.get("key_events") or [],
            "entities": record.get("entities") or [], "recommendations": [], "guidance": None,
            "description_status": record.get("description_status"), "incomplete_reason": record.get("incomplete_reason"),
            "sentiment": None, "sentiment_choice": record.get("sentiment_choice"), "risk": record.get("risk"),
            "risk_probabilities": {}, "judgement_status": record.get("judgement_status") or {},
            "analyzed_run_id": record["run_id"]}


def main() -> None:
    """Find off-story trends without kept content and restore it (dry run unless `--apply`)."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Write the repaired analyses.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"])[os.environ["PROCESSOR_MONGODB_DATABASE"]]
    query = {"analysis.on_story": {"$in": sorted(OFF_STORY_LEVELS)}, "analysis.content_run_id": {"$exists": False}}
    for trend in db.trends.find(query, projection={"analysis": 1, "title": 1, "namespace": 1, "status": 1}):
        previous = on_story_content(db, trend)
        if previous is None:
            logger.warning("no on-story record to restore", extra={"trend_id": trend["_id"]})
            print(json.dumps({"trend_id": trend["_id"], "action": "skip", "reason": "no on-story record"}, ensure_ascii=False))
            continue
        current = trend["analysis"]
        repaired = keep_story_content(current, previous, model_title=current.get("title"),
                                      run_id=current.get("analyzed_run_id"))
        repaired["off_story_content"]["title"] = None  # The model title of that run was not kept on the trend.
        print(json.dumps({"trend_id": trend["_id"], "namespace": trend.get("namespace"), "status": trend.get("status"),
                          "title": trend.get("title"), "summary_before": current.get("summary"),
                          "summary_after": repaired.get("summary"), "content_run_id": repaired.get("content_run_id"),
                          "analysis_before": current}, ensure_ascii=False, default=str))
        if args.apply:
            db.trends.update_one({"_id": trend["_id"], "analysis.analyzed_run_id": current.get("analyzed_run_id")},
                                 {"$set": {"analysis": repaired}})
            logger.info("trend content restored", extra={"trend_id": trend["_id"], "content_run_id": repaired.get("content_run_id")})


if __name__ == "__main__":
    main()
