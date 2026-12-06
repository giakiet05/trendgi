"""Measure the topic-analysis-v9 domain question against hand labels, without writing to MongoDB.

Lab for v0.9.1 plan 3.13 (ADR-0047). It reuses the topics of one backtest (the 3.17 naming lab set), rebuilds the
evidence of each topic's last analysis with `AnalyzeTopicsStep._input`, and sends the production v9 Decisions call
(coherence, scope, domain) only; no description call, no write.

Usage (inside a processor container with this worktree's `src` on PYTHONPATH):
    python run_domain_lab.py dump --namespace bt-66k-v09-prompt-v7-v5 --output topics.jsonl
    python run_domain_lab.py run --namespace bt-66k-v09-prompt-v7-v5 --output decisions.jsonl [--estimate]
    python run_domain_lab.py score --labels labels.jsonl --decisions decisions.jsonl
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace

from trend_processor.processing.topic_analysis import DOMAINS, QUESTIONS, OpenAITopicAnalyzer, judgement_from, render_evidence

logger = logging.getLogger("domain_lab")
# Rough Vietnamese/English mix measured on stored usage; only used for the pre-run estimate.
CHARS_PER_TOKEN = 3.0
NOISE_SCOPES = {"NOISE", "COMMERCIAL", "CHITCHAT"}


def lab_topics(db, namespace: str) -> Iterator[tuple[dict, object]]:
    """Yield `(topic, TopicInput)` of every analyzed non-NOISE topic of a backtest, in topic ID order.

    Args:
        db: Processor database (read only).
        namespace: Backtest topic namespace.

    Yields:
        The topic document and the evidence of its last analysis, without `previous_name`.
    """

    from trend_processor.steps.analyze_topics import AnalyzeTopicsStep

    query = {"namespace": namespace, "analysis.name": {"$exists": True}}
    for topic in db.topics.find(query).sort("_id", 1):
        analysis = topic["analysis"]
        if analysis.get("scope") in NOISE_SCOPES:
            continue
        yield topic, replace(AnalyzeTopicsStep._input(db, topic, analysis["analyzed_run_id"]), previous_name=None)


def connect():
    """Open the processor database from `PROCESSOR_MONGODB_URI`."""

    from pymongo import MongoClient

    return MongoClient(os.environ["PROCESSOR_MONGODB_URI"]).get_default_database()


def dump(args: argparse.Namespace) -> int:
    """Write the name, summary, keywords and key points of every lab topic for hand labelling."""

    db = connect()
    with open(args.output, "w", encoding="utf-8") as out:
        for topic, _ in lab_topics(db, args.namespace):
            analysis = topic["analysis"]
            out.write(json.dumps({"id": topic["_id"], "scope": analysis.get("scope"), "size": topic.get("size"),
                                  "name": analysis.get("name"), "summary": analysis.get("summary"),
                                  "key_points": analysis.get("key_points") or [],
                                  "keywords": [keyword["term"] for keyword in topic.get("keywords", [])[:10]]},
                                 ensure_ascii=False) + "\n")
    return 0


def run(args: argparse.Namespace) -> int:
    """Send the v9 Decisions call for every lab topic and write one JSONL line per topic."""

    from trend_processor.config import LLMSettings

    db = connect()
    topics = list(lab_topics(db, args.namespace))
    if args.estimate:
        chars = sum(len(render_evidence(topic_input)) + len(json.dumps(QUESTIONS)) for _, topic_input in topics)
        print(json.dumps({"topics": len(topics), "input_tokens_est": round(chars / CHARS_PER_TOKEN)}))
        return 0
    settings = LLMSettings.from_env(os.environ)
    if settings is None:
        logger.error("LLM settings missing; set LLM_PROVIDER and LLM_MODEL")
        return 1
    client = OpenAITopicAnalyzer(settings)._get_client()
    totals = Counter()
    with open(args.output, "w", encoding="utf-8") as out:
        for topic, topic_input in topics:
            decision = client.decisions.create(model=settings.model, input=render_evidence(topic_input), questions=QUESTIONS)
            answers = {answer.name: judgement_from(answer) for answer in decision.answers}
            domain, scope = answers.get("domain"), answers.get("scope")
            usage = {"input_tokens": decision.usage.input_tokens, "output_tokens": decision.usage.output_tokens}
            totals.update(usage)
            out.write(json.dumps({"id": topic["_id"], "stored_scope": topic["analysis"].get("scope"),
                                  "scope": scope.choice if scope else None,
                                  "domain": domain.choice if domain else None, "domain_status": domain.status if domain else "MISSING",
                                  "domain_confidence": domain.confidence if domain else None,
                                  "domain_probabilities": domain.probabilities if domain else {}, "usage": usage},
                                 ensure_ascii=False) + "\n")
            logger.info("topic scored", extra={"topic_id": topic["_id"]})
    print(json.dumps(dict(totals)))
    return 0


def read_jsonl(path: str) -> dict[str, dict]:
    """Read a JSONL file keyed by `id`."""

    with open(path, encoding="utf-8") as handle:
        return {row["id"]: row for row in map(json.loads, filter(str.strip, handle))}


def score(args: argparse.Namespace) -> int:
    """Print accuracy, a confusion matrix, per-domain precision/recall and accuracy by confidence as JSON."""

    labels, decisions = read_jsonl(args.labels), read_jsonl(args.decisions)
    pairs = [(labels[key]["domain"], decisions[key]["domain"], decisions[key].get("domain_confidence") or 0.0,
              labels[key].get("intersect", False)) for key in labels if key in decisions]
    confusion = {gold: {pred: 0 for pred in (*DOMAINS, None)} for gold in DOMAINS}
    for gold, pred, _, _ in pairs:
        confusion[gold][pred] += 1
    per_domain = {}
    for domain in DOMAINS:
        tp = confusion[domain][domain]
        predicted = sum(1 for _, pred, _, _ in pairs if pred == domain)
        actual = sum(confusion[domain].values())
        per_domain[domain] = {"support": actual, "precision": round(tp / predicted, 3) if predicted else None,
                              "recall": round(tp / actual, 3) if actual else None}
    buckets = {}
    for low, high in ((0.0, 0.6), (0.6, 0.8), (0.8, 0.95), (0.95, 1.01)):
        inside = [(gold, pred) for gold, pred, confidence, _ in pairs if low <= confidence < high]
        buckets[f"{low:.2f}-{min(high, 1.0):.2f}"] = {"n": len(inside), "accuracy": round(sum(g == p for g, p in inside) / len(inside), 3) if inside else None}
    intersect = [(gold, pred) for gold, pred, _, crossing in pairs if crossing]
    result = {
        "n": len(pairs), "accuracy": round(sum(g == p for g, p, _, _ in pairs) / len(pairs), 3),
        "intersect_n": len(intersect), "intersect_accuracy": round(sum(g == p for g, p in intersect) / len(intersect), 3) if intersect else None,
        "per_domain": per_domain, "confidence_buckets": buckets,
        "confusion": {gold: {str(pred): count for pred, count in row.items() if count} for gold, row in confusion.items()},
        "errors": [{"id": key, "gold": labels[key]["domain"], "pred": decisions[key]["domain"], "name": labels[key].get("name"),
                    "confidence": decisions[key].get("domain_confidence")} for key in labels
                   if key in decisions and labels[key]["domain"] != decisions[key]["domain"]],
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    """Dispatch the lab subcommands."""

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("dump", "run"):
        command = sub.add_parser(name)
        command.add_argument("--namespace", required=True)
        command.add_argument("--output", required=True)
        if name == "run":
            command.add_argument("--estimate", action="store_true", help="Count input characters only; no LLM call.")
    scorer = sub.add_parser("score")
    scorer.add_argument("--labels", required=True)
    scorer.add_argument("--decisions", required=True)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return {"dump": dump, "run": run, "score": score}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
