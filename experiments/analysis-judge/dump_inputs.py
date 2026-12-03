"""Dump the evidence ANALYZE_TOPICS / ANALYZE_TRENDS send to the model, for replaying prompts offline (plan v0.9 3.4 step 6).

For every topic and trend of the given backtest namespaces, the script rebuilds `TopicInput` / `TrendInput`
with the processor's own `_input` methods, so the evidence (post selection, ordering, rendering) is exactly
what the current processor code sends. Prompts are then compared on the same evidence without re-running a
66k series (which would miss the analysis cache, about 2.6M input tokens).

What "the same evidence" means here: the input is rebuilt from the topic and trend documents as they are
now, at the run of their latest analysis. The LLM cache stores only a hash of the evidence it saw, so the
evidence of earlier runs (for example the run that opened a trend) cannot be recovered. Both prompt versions
are replayed on this one frozen evidence, which is what a paired comparison needs.

Each record also carries:

- `label`: the trend label the item tracks in that run (`tracked_label` of the ground-truth scorer), or None;
- `card_label`: the label whose reference card the output is checked against (see `card_label`), or None;
- `rendered_evidence`: the exact text both LLM calls receive; for trends also `rendered_evidence_naming`,
  the same evidence without the locked story, i.e. what a trend's opening analysis sees;
- `stored_output`: the analysis the series stored, with its prompt version, as a baseline for the checks.

Read only. Run inside the processor container, next to copies of the ground-truth scorer modules:

    docker cp experiments/analysis-judge/dump_inputs.py deploy-processor-1:/tmp/judge/dump_inputs.py
    docker cp experiments/ground-truth/trend_scoring.py deploy-processor-1:/tmp/judge/  # also scoring.py, trend_taxonomy.py
    docker cp experiments/ground-truth/sets/trend-labels-20261127/labels.jsonl deploy-processor-1:/tmp/judge/labels.jsonl
    docker exec deploy-processor-1 python /tmp/judge/dump_inputs.py --labels /tmp/judge/labels.jsonl \
        --namespace bt-66k-v08-episode --output /tmp/judge/inputs.jsonl
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import sys
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any

from trend_scoring import NOISE_LABEL, tracked_label

logging.basicConfig(level=logging.INFO, format='{"time":"%(asctime)s","level":"%(levelname)s","msg":"%(message)s"}')
logger = logging.getLogger("dump_inputs")

TOPIC_FIELDS = ("name", "summary", "key_points", "search_queries", "scope", "coherence", "flagged", "prompt_version")
TREND_FIELDS = ("title", "summary", "key_events", "entities", "recommendations", "sentiment", "risk",
                "on_story", "on_story_probabilities", "prompt_version")


def to_json(value: Any) -> Any:
    """Convert dataclasses, tuples and datetimes into JSON-safe values, recursively.

    Args:
        value: Any value found in a `TopicInput` / `TrendInput` or a stored analysis.

    Returns:
        A value `json.dumps` accepts; datetimes become ISO 8601 strings.
    """

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: to_json(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): to_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_json(item) for item in value]
    return value


def load_labels(path: str) -> dict[str, str]:
    """Read `labels.jsonl` into content item ID -> label, leaving out `unsure` rows as the scorer does.

    Raises:
        ValueError: When a line is not valid JSON.
    """

    labels: dict[str, str] = {}
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc}") from exc
            if not row.get("unsure"):
                labels[row["content_item_id"]] = row["label"]
    return labels


def label_item(member_ids: Sequence[str], present_ids: Sequence[str], labels: Mapping[str, str]) -> dict[str, Any]:
    """Describe the labeled make-up of one topic in one run.

    Args:
        member_ids: Content item IDs assigned to the topic in the run.
        present_ids: Content item IDs of every document of the run.
        labels: Content item ID -> label.

    Returns:
        `label` (tracked trend label or None), `label_share`, `majority` (most common label including noise),
        `noise_share` and `labeled` (labeled member count).
    """

    inside = Counter(labels[item] for item in member_ids if item in labels)
    in_run = Counter(labels[item] for item in present_ids if item in labels)
    label, share = tracked_label(inside, in_run)
    labeled = sum(inside.values())
    majority = sorted(inside.items(), key=lambda item: (-item[1], item[0]))[0][0] if inside else None
    return {"label": label, "label_share": share, "majority": majority, "labeled": labeled,
            "noise_share": round(inside[NOISE_LABEL] / labeled, 4) if labeled else None}


def stored_output(analysis: Mapping[str, Any] | None, fields: Sequence[str]) -> dict[str, Any] | None:
    """Pick the stored analysis fields used as baseline output, or None when the item was never analyzed."""

    if not analysis:
        return None
    return {field: to_json(analysis.get(field)) for field in fields}


def card_label(kind: str, labeling: Mapping[str, Any]) -> str | None:
    """Choose the reference card an output is held to.

    A trend is the story that caused its surge, so it is held to its tracked label even when that story is a
    small share of its topic (the ECCO case). A topic is named after what most of its posts discuss, so it is
    held to a card only when the tracked label is also the majority label: a container topic that swallowed most
    of a small story (tracked by recall) is not expected to be named after that story (plan 3.4 step 4).

    Args:
        kind: `topic` or `trend`.
        labeling: Output of `label_item`.

    Returns:
        The card label, or None.
    """

    label = labeling.get("label")
    if kind == "trend" or label is None:
        return label
    return label if labeling.get("majority") == label else None


class Dumper:
    """Rebuild analysis inputs of one namespace from MongoDB with the processor's own input builders."""

    def __init__(self, db: Any, labels: Mapping[str, str]) -> None:
        """Keep the database handle and the labels.

        Args:
            db: Processor database (read only).
            labels: Content item ID -> label.
        """

        self._db = db
        self._labels = labels
        self._present: dict[str, list[str]] = {}

    def _present_ids(self, run_id: str) -> list[str]:
        """Content item IDs of one run's documents, cached because many items share a run."""

        if run_id not in self._present:
            self._present[run_id] = [row["content_item_id"] for row in self._db["run_documents"].find(
                {"run_id": run_id}, projection={"content_item_id": 1})]
        return self._present[run_id]

    def _labeling(self, topic_id: str, run_id: str) -> dict[str, Any]:
        """Label the topic's members in one run."""

        members = [row["content_item_id"] for row in self._db["topic_assignments"].find(
            {"run_id": run_id, "topic_id": topic_id}, projection={"content_item_id": 1})]
        return label_item(members, self._present_ids(run_id), self._labels)

    def topics(self, namespace: str) -> Iterator[dict[str, Any]]:
        """Yield one record per analyzed topic of the namespace.

        Raises:
            pymongo.errors.PyMongoError: On database failures.
        """

        from trend_processor.processing.topic_analysis import render_evidence
        from trend_processor.steps.analyze_topics import AnalyzeTopicsStep

        for topic in self._db["topics"].find({"namespace": namespace}).sort("_id", 1):
            if not topic.get("analysis"):
                continue
            latest = self._db["topic_analyses"].find_one({"topic_id": topic["_id"]}, sort=[("evaluated_at", -1)],
                                                         projection={"run_id": 1, "evaluated_at": 1})
            run_id = latest["run_id"] if latest else topic.get("last_run_id")
            if not run_id:
                logger.warning("topic %s has no run to rebuild its input from, skipped", topic["_id"])
                continue
            previous = None
            if latest and latest.get("evaluated_at") is not None:
                prior = self._db["topic_analyses"].find_one(
                    {"topic_id": topic["_id"], "evaluated_at": {"$lt": latest["evaluated_at"]}},
                    sort=[("evaluated_at", -1)], projection={"name": 1},
                )
                previous = prior.get("name") if prior else None
            topic_input = dataclasses.replace(AnalyzeTopicsStep._input(self._db, topic, run_id), previous_name=previous)
            labeling = self._labeling(topic["_id"], run_id)
            yield {"item_id": topic["_id"], "kind": "topic", "namespace": namespace, "run_id": run_id,
                   **labeling, "card_label": card_label("topic", labeling), "flagged": bool(topic["analysis"].get("flagged")),
                   "input": to_json(topic_input), "rendered_evidence": render_evidence(topic_input),
                   "stored_output": stored_output(topic["analysis"], TOPIC_FIELDS)}

    def trends(self, namespace: str) -> Iterator[dict[str, Any]]:
        """Yield one record per analyzed trend of the namespace.

        Raises:
            pymongo.errors.PyMongoError: On database failures.
        """

        from trend_processor.processing.trend_analysis import render_trend_evidence
        from trend_processor.steps.analyze_trends import AnalyzeTrendsStep

        for trend in self._db["trends"].find({"namespace": namespace}).sort("created_at", 1):
            if not trend.get("analysis"):
                continue
            latest = self._db["trend_analyses"].find_one({"trend_id": trend["_id"]}, sort=[("evaluated_at", -1)],
                                                         projection={"run_id": 1, "model_title": 1})
            run_id = latest["run_id"] if latest else trend.get("last_run_id")
            if not run_id:
                logger.warning("trend %s has no run to rebuild its input from, skipped", trend["_id"])
                continue
            topic = self._db["topics"].find_one({"_id": trend["topic_id"]}) or {}
            observation = (self._db["trend_observations"].find_one({"trend_id": trend["_id"], "run_id": run_id})
                           or self._db["trend_observations"].find_one({"trend_id": trend["_id"]}, sort=[("run_id", -1)]) or {})
            trend_input = AnalyzeTrendsStep._input(self._db, trend, topic, observation, run_id)
            naming = dataclasses.replace(trend_input, identity=None, current_title=None)
            output = stored_output(trend["analysis"], TREND_FIELDS)
            if output is not None:
                output["model_title"] = latest.get("model_title") if latest else None
            labeling = self._labeling(trend["topic_id"], trend.get("created_by_run_id") or run_id)
            yield {"item_id": trend["_id"], "kind": "trend", "namespace": namespace, "run_id": run_id,
                   "topic_id": trend["topic_id"], "opened_by_run_id": trend.get("created_by_run_id"),
                   "status": trend.get("status"), **labeling, "card_label": card_label("trend", labeling),
                   "flagged": False, "input": to_json(trend_input), "rendered_evidence": render_trend_evidence(trend_input),
                   "rendered_evidence_naming": render_trend_evidence(naming), "stored_output": output}


def main(argv: Sequence[str] | None = None) -> int:
    """Dump inputs of every requested namespace to one JSONL file.

    Returns:
        0 on success, 1 on a database failure.
    """

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", required=True, help="labels.jsonl of the trend label set")
    parser.add_argument("--namespace", action="append", required=True, help="backtest namespace; repeat for several")
    parser.add_argument("--output", required=True, help="where to write the JSONL dump")
    args = parser.parse_args(argv)

    from trend_processor.config import Settings
    from trend_processor.storage.mongo import connect

    labels = load_labels(args.labels)
    settings = Settings.from_env()
    counts: Counter[str] = Counter()
    try:
        with connect(settings.mongo) as client, open(args.output, "w", encoding="utf-8") as out:
            dumper = Dumper(client[settings.mongo.database], labels)
            for namespace in args.namespace:
                for record in (*dumper.topics(namespace), *dumper.trends(namespace)):
                    out.write(json.dumps(record, ensure_ascii=False) + "\n")
                    counts[f"{namespace} {record['kind']}"] += 1
                    counts[f"{namespace} {record['kind']} labeled"] += record["label"] is not None
    except Exception:
        logger.exception("dump failed")
        return 1
    logger.info("dumped %s to %s", dict(counts), args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
