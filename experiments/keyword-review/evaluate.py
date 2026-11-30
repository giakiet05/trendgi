"""Measure how often the LLM keyword reviewer agrees with admins (plan v0.8 section 3.7, ADR-0034).

Reads proposals an admin already APPROVED or REJECTED, asks the reviewer for each (through the shared LLM
cache, so a rerun costs nothing), and reports agreement plus a confusion table. Run inside the processor
container against a database that has human decisions:

    python evaluate.py --output /tmp/keyword-review.json [--limit 100] [--statuses APPROVED,REJECTED]

`--statuses PENDING --limit 5` is a smoke run on undecided proposals: it shows the reviewer's answers but
cannot compute agreement. Nothing is written to `keyword_proposals`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter

from trend_processor.config import Settings
from trend_processor.processing.keyword_review import (
    PastKeyword,
    ReviewInput,
    build_reviewer,
    identity_of,
    render_review_input,
)
from trend_processor.processing.llm_cache import (
    KEYWORD_KIND,
    AnalysisCache,
    decode_review,
    encode_review,
)
from trend_processor.processing.topic_analysis import render_evidence
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import (
    KEYWORD_PROPOSALS,
    LLM_ANALYSIS_CACHE,
    SCRAPER_KEYWORDS,
    TOPICS,
    TRENDS,
)

logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
logger = logging.getLogger("keyword_review_evaluate")
HUMAN = {"APPROVED": "APPROVE", "REJECTED": "REJECT"}


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse command-line options."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--statuses", default="APPROVED,REJECTED", help="Comma-separated proposal statuses to review.")
    parser.add_argument("--limit", type=int, default=0, help="Review at most this many proposals (0: all).")
    parser.add_argument("--output", required=True, help="JSON report path.")
    return parser.parse_args(argv)


def main(argv: list[str]) -> int:
    """Review the selected proposals and write the agreement report.

    Returns:
        Process exit code (2 when the LLM is not configured).
    """

    args = parse_args(argv)
    settings = Settings.from_env(os.environ)
    if settings.llm is None:
        logger.error("LLM_PROVIDER is not configured")
        return 2
    reviewer, identity = build_reviewer(settings.llm), identity_of(settings.llm)
    statuses = [status.strip() for status in args.statuses.split(",") if status.strip()]
    rows, usage = [], Counter()
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        cache = AnalysisCache(db[LLM_ANALYSIS_CACHE], enabled=settings.llm.cache)
        cursor = db[KEYWORD_PROPOSALS].find({"status": {"$in": statuses}}).sort("created_at", 1)
        proposals = list(cursor.limit(args.limit) if args.limit else cursor)
        keywords = list(db[SCRAPER_KEYWORDS].find({}, projection={"query": 1, "is_active": 1, "origin": 1, "items_into_topic": 1,
                                                                   "empty_crawls": 1, "disabled_reason": 1}))
        active = sorted({keyword["query"] for keyword in keywords if keyword.get("is_active")})
        for proposal in proposals:
            topic = db[TOPICS].find_one({"_id": proposal["topic_id"]})
            if topic is None:
                logger.warning(f"topic {proposal['topic_id']} of proposal {proposal['_id']} is gone; skipped")
                continue
            analysis = topic.get("analysis") or {}
            run_id = topic.get("last_run_id") or proposal.get("created_by_run_id")
            evidence = render_evidence(AnalyzeTopicsStep._input(db, topic, run_id))  # noqa: SLF001 - same evidence as the step
            trend = db[TRENDS].find_one({"topic_id": topic["_id"], "namespace": None}, projection={"status": 1})
            # Judge each proposal as the admin saw it: its own keyword is not "already running".
            own = [k for k in keywords if (k.get("origin") or {}).get("topic_id") == topic["_id"] and k["query"] != proposal["query"]]
            item = ReviewInput(query=proposal["query"], topic_name=analysis.get("name"), topic_summary=analysis.get("summary"), evidence=evidence,
                               trend_status=trend["status"] if trend else None,
                               topic_keywords=sorted({k["query"] for k in own if k.get("is_active")}),
                               active_keywords=[query for query in active if query != proposal["query"]],
                               past_keywords=[PastKeyword(k["query"], bool(k.get("is_active")), int(k.get("items_into_topic") or 0),
                                                          int(k.get("empty_crawls") or 0), k.get("disabled_reason")) for k in own])
            result, hit = cache.analyze(KEYWORD_KIND, identity.key, render_review_input(item), lambda item=item: reviewer.review(item),
                                        encode_review, decode_review)
            usage.update(result.usage)
            rows.append({"proposal_id": proposal["_id"], "query": proposal["query"], "status": proposal["status"],
                         "human": HUMAN.get(proposal["status"]), "llm": result.decision, "score": result.score, "reason": result.reason,
                         "review_status": result.status, "cache_hit": hit})
    judged = [row for row in rows if row["human"] and row["llm"]]
    confusion = Counter(f"{row['human']}->{row['llm']}" for row in judged)
    agreement = sum(row["human"] == row["llm"] for row in judged) / len(judged) if judged else None
    report = {"identity_key": identity.key, "model": identity.model, "reviewed": len(rows), "judged": len(judged),
              "agreement": agreement, "confusion": dict(confusion), "usage": dict(usage), "rows": rows}
    with open(args.output, "w", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    logger.info(f"reviewed={len(rows)} judged={len(judged)} agreement={agreement} confusion={dict(confusion)} usage={dict(usage)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
