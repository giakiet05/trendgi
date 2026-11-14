"""Export the stratified ground-truth sample of one reference run from the processor database.

Read-only on MongoDB. Writes `sample.jsonl` (IDs, strata, weights), `texts.jsonl` (raw title and
text for annotation, not committed) and `manifest.json` into the output directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pymongo import MongoClient
from pymongo.database import Database

from sampling import Candidate, SampleResult, SamplingPlan, sample

logger = logging.getLogger("ground_truth.export_sample")
# Same flags the Processing stage excludes (trend_processor.preprocessing.cleaning.EXCLUDING_FLAGS).
EXCLUDING_FLAGS = ("empty_text", "bot_author", "reply", "low_content")
LOOKUP_BATCH = 2000

DEFAULT_PLAN = SamplingPlan(
    seed=20261105,
    expanded_group_quota={
        "olympia": 28, "france_unrest": 28, "iphone_duo": 28, "bigbang": 28, "halloween": 28,
        "organ_donation": 28, "california_fitness": 28,
        "finance_gold": 16, "finance_stocks": 16, "finance_crypto": 16,
    },
    expanded_source_power=0.5,
    expanded_min_per_source=5,
    expanded_outlier_share=0.25,
    seed_quota={
        "news": {"clustered": 50, "outlier": 30},
        "tiktok": {"clustered": 30, "outlier": 20},
        "youtube": {"clustered": 24, "outlier": 16},
        "threads": {"clustered": 14, "outlier": 6},
    },
    excluded_quota=30,
    short_quota=20,
    topic_minimum=8,
)


def load_population(db: Database, *, run_id: str) -> tuple[list[Candidate], dict]:
    """Load every document of the reference run's evaluation window.

    Args:
        db: Processor database.
        run_id: Reference pipeline run (EVALUATE, INGEST or REPROCESS with Processing).

    Returns:
        Population documents and the run facts recorded in the manifest.

    Raises:
        LookupError: The run does not exist or has no evaluation time.
    """

    run = db["pipeline_runs"].find_one({"_id": run_id})
    if run is None or run.get("evaluated_at") is None:
        raise LookupError(f"pipeline run {run_id} not found or has no evaluated_at")
    end: datetime = run["evaluated_at"]
    start = end - timedelta(hours=int(run["parameters"]["cluster_window_hours"]))
    version = run["preprocessing_version"]
    documents = list(db["item_documents"].find(
        {"preprocessing_version": version, "published_at": {"$gte": start, "$lte": end}},
        projection={"content_item_id": 1, "observation_id": 1, "source": 1, "channel": 1, "flags": 1},
    ).sort("_id", 1))
    topic_of = {row["document_id"]: row["topic_id"]
                for row in db["topic_assignments"].find({"run_id": run_id}, projection={"document_id": 1, "topic_id": 1})}
    discovery: dict[str, dict] = {}
    observation_ids = [document["observation_id"] for document in documents]
    for offset in range(0, len(observation_ids), LOOKUP_BATCH):
        chunk = observation_ids[offset:offset + LOOKUP_BATCH]
        for row in db["item_observations"].find({"_id": {"$in": chunk}}, projection={"discovery": 1}):
            discovery[row["_id"]] = row.get("discovery") or {}
    population = []
    for document in documents:
        flags = document.get("flags") or {}
        found = discovery.get(document["observation_id"], {})
        excluding = next((name for name in EXCLUDING_FLAGS if flags.get(name)), None)
        population.append(Candidate(
            content_item_id=document["content_item_id"], document_id=document["_id"],
            observation_id=document["observation_id"], source=document["source"],
            scope=found.get("scope") or "seed", query=found.get("query"), channel=document.get("channel"),
            topic_id=None if excluding else topic_of.get(document["_id"]),
            excluding_flag=excluding, short_text=bool(flags.get("short_text")),
        ))
    fingerprint = hashlib.sha256("\n".join(document["_id"] for document in documents).encode("utf-8")).hexdigest()
    facts = {
        "run_id": run_id, "run_kind": run.get("kind"), "evaluated_at": end.replace(tzinfo=timezone.utc).isoformat(),
        "window_start": start.replace(tzinfo=timezone.utc).isoformat(), "preprocessing_version": version,
        "cluster_parameters": {key: run["parameters"][key] for key in
                               ("cluster_window_hours", "min_cluster_size", "min_samples", "umap_neighbors", "umap_components", "seed")},
        "population_documents": len(documents), "population_document_ids_sha256": fingerprint,
        "reference_topics": len(set(topic_of.values())),
    }
    return population, facts


def load_texts(db: Database, result: SampleResult) -> dict[str, dict]:
    """Load the raw observation fields shown to the annotator.

    Args:
        db: Processor database.
        result: Sampling result.

    Returns:
        Per observation ID: title, text, author, publication time and URL.
    """

    ids = [item.candidate.observation_id for item in result.sampled]
    texts = {}
    for row in db["item_observations"].find({"_id": {"$in": ids}}, projection={"content.title": 1, "content.text": 1,
                                                                             "author": 1, "published_at": 1, "url": 1}):
        content, author = row.get("content") or {}, row.get("author") or {}
        texts[row["_id"]] = {"title": content.get("title"), "text": content.get("text"),
                             "author": author.get("display_name") or author.get("username"),
                             "published_at": row.get("published_at"), "url": row.get("url")}
    return texts


def write_outputs(output: Path, result: SampleResult, texts: dict[str, dict], facts: dict, plan: SamplingPlan) -> None:
    """Write the sample, the annotation texts and the manifest.

    Args:
        output: Output directory (created when missing).
        result: Sampling result.
        texts: Raw fields per observation ID.
        facts: Reference-run facts.
        plan: Sampling plan.

    Raises:
        FileExistsError: The directory already holds a sample; a labeled set is never overwritten.
    """

    output.mkdir(parents=True, exist_ok=True)
    if (output / "sample.jsonl").exists():
        raise FileExistsError(f"{output / 'sample.jsonl'} already exists; choose a new output directory")
    with (output / "sample.jsonl").open("w", encoding="utf-8") as sample_file, \
            (output / "texts.jsonl").open("w", encoding="utf-8") as text_file:
        for number, item in enumerate(result.sampled, start=1):
            candidate = item.candidate
            sample_file.write(json.dumps({
                "n": number, "content_item_id": candidate.content_item_id, "document_id": candidate.document_id,
                "observation_id": candidate.observation_id, "source": candidate.source, "scope": candidate.scope,
                "query": candidate.query, "channel": candidate.channel, "stratum": item.stratum, "subkey": item.subkey,
                "weight": item.weight, "reference_topic_id": candidate.topic_id,
                "excluding_flag": candidate.excluding_flag, "short_text": candidate.short_text,
            }, ensure_ascii=False) + "\n")
            # The annotation view carries no query, cluster or stratum, so labels cannot follow the current output.
            text_file.write(json.dumps({"n": number, "source": candidate.source,
                                        **texts.get(candidate.observation_id, {})}, ensure_ascii=False) + "\n")
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "reference_run": facts, "plan": asdict(plan),
                "sampled_documents": len(result.sampled), "strata": result.strata}
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    """Run the export.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Process exit code.
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mongodb-uri", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--run-id", required=True, help="reference pipeline run whose window and clusters define the strata")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        population, facts = load_population(db, run_id=args.run_id)
        result = sample(population, DEFAULT_PLAN)
        texts = load_texts(db, result)
    missing = [item.candidate.observation_id for item in result.sampled if item.candidate.observation_id not in texts]
    if missing:
        logger.error("sampled observations are missing", extra={"missing": len(missing)})
        return 1
    write_outputs(args.output, result, texts, facts, DEFAULT_PLAN)
    logger.info("sample exported: run=%s population=%d sampled=%d output=%s",
                args.run_id, len(population), len(result.sampled), args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
