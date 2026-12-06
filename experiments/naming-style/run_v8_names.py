"""Rename the topics and trends of one backtest with the v8 topic / v7 trend prompts, without writing to MongoDB.

Lab for v0.9.1 plan 3.17. Topics reuse the scope stored by the v7 analysis, so only the description call runs
(no Decisions call) and no `previous_name` is sent, as on the first v8 run in production. Trends run the full trend
analyzer on inputs that carry the new topic names. Results go to a JSONL file; MongoDB is only read.

Usage (inside a processor container with this worktree's `src` on PYTHONPATH):
    python run_v8_names.py --namespace bt-66k-v09-prompt-v7-v5 --estimate
    python run_v8_names.py --namespace bt-66k-v09-prompt-v7-v5 --output names-v8.jsonl
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from dataclasses import replace

from pymongo import MongoClient

from trend_processor.config import LLMSettings
from trend_processor.processing.naming_rules import name_violations
from trend_processor.processing.topic_analysis import (
    DESCRIBE_INSTRUCTIONS,
    OpenAITopicAnalyzer,
    TopicDescription,
    render_describe_input,
)
from trend_processor.processing.trend_analysis import OpenAITrendAnalyzer, render_trend_evidence
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.analyze_trends import AnalyzeTrendsStep
from trend_processor.steps.evaluate_trends import observation_id

logger = logging.getLogger("naming_lab")
# Rough Vietnamese/English mix measured on stored v7 usage; only used for the pre-run estimate.
CHARS_PER_TOKEN = 3.0


def topic_inputs(db, namespace: str) -> list[tuple[dict, object, str | None]]:
    """Build the v8 description input of every analyzed topic of a backtest.

    Args:
        db: Processor database (read only).
        namespace: Backtest topic namespace.

    Returns:
        `(topic, TopicInput without previous_name, stored scope)` in topic ID order.
    """

    rows = []
    for topic in db.topics.find({"namespace": namespace, "analysis.name": {"$exists": True}}).sort("_id", 1):
        analysis = topic["analysis"]
        topic_input = replace(AnalyzeTopicsStep._input(db, topic, analysis["analyzed_run_id"]), previous_name=None)
        rows.append((topic, topic_input, analysis.get("scope")))
    return rows


def describe(analyzer: OpenAITopicAnalyzer, topic_input, scope: str | None) -> tuple[str | None, dict]:
    """Run only the description call of the topic analyzer.

    Args:
        analyzer: OpenAI topic analyzer (its client and settings are reused).
        topic_input: Topic evidence.
        scope: Scope stored by the earlier analysis.

    Returns:
        `(name or None when refused/incomplete, usage)`.
    """

    settings, client = analyzer._settings, analyzer._get_client()
    response = client.responses.parse(model=settings.model, instructions=DESCRIBE_INSTRUCTIONS,
                                      input=render_describe_input(topic_input, scope=scope), text_format=TopicDescription,
                                      reasoning={"effort": settings.reasoning_effort},
                                      max_output_tokens=settings.max_output_tokens, store=False)
    status, name, _, _ = analyzer._description(response)
    usage = {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}
    return (name if status == "OK" else None), usage


def main() -> int:
    """Estimate or run the naming lab and write one JSONL line per topic and trend.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--output", default="names-v8.jsonl")
    parser.add_argument("--estimate", action="store_true", help="Count input characters only; no LLM call.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    db = MongoClient(os.environ["PROCESSOR_MONGODB_URI"]).get_default_database()
    topics = topic_inputs(db, args.namespace)
    trends = list(db.trends.find({"namespace": args.namespace}).sort("_id", 1))
    if args.estimate:
        chars = sum(len(DESCRIBE_INSTRUCTIONS) + len(render_describe_input(t, scope=s)) for _, t, s in topics)
        print(json.dumps({"topics": len(topics), "trends": len(trends),
                          "topic_input_tokens_est": round(chars / CHARS_PER_TOKEN)}))
        return 0

    settings = LLMSettings.from_env(os.environ)
    if settings is None:
        logger.error("LLM settings missing; set LLM_PROVIDER and LLM_MODEL")
        return 1
    topic_analyzer, trend_analyzer = OpenAITopicAnalyzer(settings), OpenAITrendAnalyzer(settings)
    new_names: dict[str, str] = {}
    totals = {"input_tokens": 0, "output_tokens": 0}
    with open(args.output, "w", encoding="utf-8") as out:
        for topic, topic_input, scope in topics:
            name, usage = describe(topic_analyzer, topic_input, scope)
            totals = {key: totals[key] + usage[key] for key in totals}
            if name:
                new_names[topic["_id"]] = name
            out.write(json.dumps({"kind": "topic", "id": topic["_id"], "scope": scope, "size": topic.get("size"),
                                  "v7": topic["analysis"]["name"], "v8": name,
                                  "v8_violations": list(name_violations(name)) if name else None, "usage": usage},
                                 ensure_ascii=False) + "\n")
            logger.info("topic renamed", extra={"topic_id": topic["_id"]})
        for trend in trends:
            topic = db.topics.find_one({"_id": trend["topic_id"]}) or {}
            if trend["topic_id"] in new_names:
                topic = {**topic, "analysis": {**(topic.get("analysis") or {}), "name": new_names[trend["topic_id"]]}}
            run_id = trend.get("last_run_id")
            observation = db.trend_observations.find_one({"_id": observation_id(run_id, trend["_id"])}) or {}
            trend_input = AnalyzeTrendsStep._input(db, trend, topic, observation, run_id)
            result = trend_analyzer.analyze(trend_input)
            totals = {key: totals[key] + result.usage[key] for key in totals}
            out.write(json.dumps({"kind": "trend", "id": trend["_id"], "v7_title": trend.get("title"),
                                  "name": new_names.get(trend["topic_id"]), "development": result.development,
                                  "status": result.description_status, "evidence_chars": len(render_trend_evidence(trend_input)),
                                  "usage": {k: result.usage[k] for k in totals}}, ensure_ascii=False) + "\n")
            logger.info("trend analyzed", extra={"trend_id": trend["_id"]})
    print(json.dumps(totals))
    return 0


if __name__ == "__main__":
    sys.exit(main())
