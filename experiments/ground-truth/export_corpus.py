"""Export all v3 documents from local MongoDB for independent trend labeling.

Read-only on MongoDB (`item_documents`, `item_observations`, `content_items`). Never reads
`topics`, `trends`, `run_clusters`, or `topic_assignments`.

Outputs into `--output`:
- `texts.jsonl` (gitignored): one record per `content_item_id`, sorted by `content_item_id`.
- `rules.json` (committed): the 14 cross-check regex rules.
- `prompt.md` (committed): verbatim section 2 prompt + strict JSON instructions.
- `.work/regex_matches.jsonl` (gitignored): regex hits per document for QA cross-check.
- `.work/batches_plan.json` (gitignored): deterministic batch schedule prioritizing the backtest window.
- `.work/export_summary.json` (gitignored): corpus counts, source breakdown, and sorted IDs SHA-256.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path

from pymongo import MongoClient
from pymongo.database import Database

from trend_taxonomy import (
    BACKTEST_WINDOW_END,
    BACKTEST_WINDOW_START,
    PROMPT_VERSION,
    REGEX_RULES,
    build_prompt_markdown,
    compile_regex_rules,
    format_iso_utc,
    is_in_backtest_window,
    match_regex_rules,
    sorted_ids_sha256,
)

logger = logging.getLogger("ground_truth.export_corpus")
LOOKUP_BATCH = 2000


def resolve_observation_fields(
    doc: Mapping[str, object],
    observations: Mapping[str, Mapping[str, object]],
    latest_observation_by_item: Mapping[str, str | None],
) -> dict[str, object]:
    """Resolve raw title, text, successful transcript, and tags per section 3 lookup order.

    Lookup priority per part:
    1. `item_documents.text_parts[].observation_id` matching that part name (`title`, `text`, `transcript`, `tags`).
    2. `item_documents.observation_id`.
    3. `content_items.latest_observation_id`.

    Transcript text is included ONLY when `content.transcript.status == "SUCCESS"`.

    Args:
        doc: `item_documents` record.
        observations: Loaded `item_observations` keyed by `_id`.
        latest_observation_by_item: Mapping from `content_item_id` to `latest_observation_id`.

    Returns:
        Dictionary with keys `title`, `text`, `transcript`, and `tags`.
    """

    part_obs_ids: dict[str, str] = {}
    text_parts = doc.get("text_parts")
    if isinstance(text_parts, Sequence):
        for entry in text_parts:
            if isinstance(entry, Mapping):
                part_name = entry.get("part")
                obs_id = entry.get("observation_id")
                if isinstance(part_name, str) and isinstance(obs_id, str) and part_name not in part_obs_ids:
                    part_obs_ids[part_name] = obs_id

    doc_obs_id = doc.get("observation_id") if isinstance(doc.get("observation_id"), str) else None
    item_id = str(doc["content_item_id"])
    latest_obs_id = latest_observation_by_item.get(item_id)

    def candidate_obs(part_name: str) -> list[Mapping[str, object]]:
        ids: list[str] = []
        for candidate in (part_obs_ids.get(part_name), doc_obs_id, latest_obs_id):
            if candidate and candidate not in ids:
                ids.append(candidate)
        return [observations[obs_id] for obs_id in ids if obs_id in observations]

    title: str | None = None
    for obs in candidate_obs("title"):
        content = obs.get("content") or {}
        if isinstance(content, Mapping) and content.get("title"):
            title = str(content["title"])
            break

    text: str | None = None
    for obs in candidate_obs("text"):
        content = obs.get("content") or {}
        if isinstance(content, Mapping) and content.get("text"):
            text = str(content["text"])
            break

    transcript: str | None = None
    for obs in candidate_obs("transcript"):
        content = obs.get("content") or {}
        if not isinstance(content, Mapping):
            continue
        raw_transcript = content.get("transcript")
        if (
            isinstance(raw_transcript, Mapping)
            and raw_transcript.get("status") == "SUCCESS"
            and raw_transcript.get("text")
        ):
            transcript = str(raw_transcript["text"])
            break

    tags: list[str] = []
    for obs in candidate_obs("tags"):
        content = obs.get("content") or {}
        if isinstance(content, Mapping):
            raw_tags = content.get("tags")
            if isinstance(raw_tags, Sequence) and not isinstance(raw_tags, (str, bytes)):
                tags = [str(tag) for tag in raw_tags if tag]
                if tags:
                    break

    return {"title": title, "text": text, "transcript": transcript, "tags": tags}


def build_batch_plan(
    docs: Sequence[Mapping[str, object]],
    batch_size: int,
) -> list[dict[str, object]]:
    """Build deterministic batch assignments, scheduling backtest-window documents first.

    Args:
        docs: Exported documents sorted by `content_item_id`.
        batch_size: Maximum number of documents per batch (recommended 30-50).

    Returns:
        List of batch descriptors with `batch_id`, `tier` (`backtest` or `outside`), and
        ordered `content_item_ids`.

    Raises:
        ValueError: `batch_size` is not positive.
    """

    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    backtest_ids = [str(doc["content_item_id"]) for doc in docs if doc.get("in_backtest_window")]
    outside_ids = [str(doc["content_item_id"]) for doc in docs if not doc.get("in_backtest_window")]

    plan: list[dict[str, object]] = []
    batch_index = 0
    for tier, ids in (("backtest", backtest_ids), ("outside", outside_ids)):
        for offset in range(0, len(ids), batch_size):
            chunk = ids[offset : offset + batch_size]
            plan.append(
                {
                    "batch_id": batch_index,
                    "tier": tier,
                    "count": len(chunk),
                    "content_item_ids": chunk,
                }
            )
            batch_index += 1
    return plan


def load_v3_corpus(db: Database, preprocessing_version: str = "v3") -> list[dict[str, object]]:
    """Load all documents of `preprocessing_version` and join their raw observation fields.

    Args:
        db: Read-only MongoDB database (`trend_detection`).
        preprocessing_version: Target preprocessing version (default `"v3"`).

    Returns:
        List of exported document records sorted by `content_item_id`.

    Raises:
        ValueError: Duplicate `content_item_id` found for the preprocessing version.
    """

    logger.info("querying item_documents for preprocessing_version=%s", preprocessing_version)
    raw_docs = list(
        db["item_documents"]
        .find(
            {"preprocessing_version": preprocessing_version},
            projection={
                "_id": 1,
                "content_item_id": 1,
                "observation_id": 1,
                "source": 1,
                "channel": 1,
                "published_at": 1,
                "collected_at": 1,
                "analysis_text": 1,
                "text_parts": 1,
                "flags": 1,
            },
        )
        .sort("content_item_id", 1)
    )
    logger.info("loaded %d item_documents", len(raw_docs))

    item_ids = [str(doc["content_item_id"]) for doc in raw_docs]
    if len(item_ids) != len(set(item_ids)):
        raise ValueError("duplicate content_item_id found in item_documents")

    latest_obs_by_item: dict[str, str | None] = {}
    for offset in range(0, len(item_ids), LOOKUP_BATCH):
        chunk = item_ids[offset : offset + LOOKUP_BATCH]
        for row in db["content_items"].find(
            {"_id": {"$in": chunk}},
            projection={"_id": 1, "latest_observation_id": 1},
        ):
            latest_obs_by_item[str(row["_id"])] = row.get("latest_observation_id")

    obs_ids_set: set[str] = set()
    for doc in raw_docs:
        if isinstance(doc.get("observation_id"), str):
            obs_ids_set.add(doc["observation_id"])
        for part in doc.get("text_parts") or ():
            if isinstance(part, Mapping) and isinstance(part.get("observation_id"), str):
                obs_ids_set.add(part["observation_id"])
        latest_id = latest_obs_by_item.get(str(doc["content_item_id"]))
        if isinstance(latest_id, str):
            obs_ids_set.add(latest_id)

    obs_ids = sorted(obs_ids_set)
    logger.info("fetching %d distinct item_observations", len(obs_ids))
    observations: dict[str, dict[str, object]] = {}
    for offset in range(0, len(obs_ids), LOOKUP_BATCH):
        chunk = obs_ids[offset : offset + LOOKUP_BATCH]
        for row in db["item_observations"].find(
            {"_id": {"$in": chunk}},
            projection={
                "_id": 1,
                "content.title": 1,
                "content.text": 1,
                "content.tags": 1,
                "content.transcript.status": 1,
                "content.transcript.text": 1,
            },
        ):
            observations[str(row["_id"])] = row

    exported: list[dict[str, object]] = []
    for doc in raw_docs:
        fields = resolve_observation_fields(doc, observations, latest_obs_by_item)
        published_iso = format_iso_utc(doc.get("published_at"))
        collected_iso = format_iso_utc(doc.get("collected_at"))
        exported.append(
            {
                "content_item_id": str(doc["content_item_id"]),
                "document_id": str(doc["_id"]),
                "source": str(doc.get("source") or ""),
                "channel": doc.get("channel"),
                "published_at": published_iso,
                "collected_at": collected_iso,
                "in_backtest_window": is_in_backtest_window(published_iso),
                "flags": doc.get("flags") or {},
                "analysis_text": doc.get("analysis_text") or "",
                "title": fields["title"],
                "text": fields["text"],
                "transcript": fields["transcript"],
                "tags": fields["tags"],
            }
        )
    return exported


def write_export_artifacts(
    output_dir: Path,
    docs: Sequence[Mapping[str, object]],
    *,
    brief_path: Path,
    batch_size: int,
    preprocessing_version: str = "v3",
) -> dict[str, object]:
    """Write `texts.jsonl`, `rules.json`, `prompt.md`, regex pre-screen, and batch schedule.

    Args:
        output_dir: Target set directory (`sets/trend-labels-20261127`).
        docs: Exported corpus sorted by `content_item_id`.
        brief_path: Path to `trend-labels-brief.md`.
        batch_size: Documents per LLM batch.
        preprocessing_version: Source preprocessing version recorded in summary.

    Returns:
        Export summary dictionary.
    """

    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir = output_dir / ".work"
    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "batches").mkdir(exist_ok=True)

    compiled = compile_regex_rules()
    source_counts: Counter[str] = Counter()
    regex_counts: Counter[str] = Counter()
    in_window_count = 0
    null_published_count = 0
    transcript_count = 0
    multi_regex_count = 0
    any_regex_count = 0

    texts_path = output_dir / "texts.jsonl"
    regex_path = work_dir / "regex_matches.jsonl"

    with (
        texts_path.open("w", encoding="utf-8") as texts_file,
        regex_path.open("w", encoding="utf-8") as regex_file,
    ):
        for doc in docs:
            texts_file.write(json.dumps(doc, ensure_ascii=False) + "\n")
            source_counts[str(doc["source"])] += 1
            if doc.get("in_backtest_window"):
                in_window_count += 1
            if doc.get("published_at") is None:
                null_published_count += 1
            if doc.get("transcript"):
                transcript_count += 1
            hits = match_regex_rules(doc, compiled)
            if hits:
                any_regex_count += 1
                if len(hits) > 1:
                    multi_regex_count += 1
                for label in hits:
                    regex_counts[label] += 1
            regex_file.write(
                json.dumps(
                    {
                        "content_item_id": doc["content_item_id"],
                        "in_backtest_window": bool(doc.get("in_backtest_window")),
                        "source": doc["source"],
                        "published_at": doc.get("published_at"),
                        "regex_matches": hits,
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )

    rules_payload = {
        "flags": "IGNORECASE|DOTALL",
        "purpose": "Cross-check regex rules from trend-labels-brief.md section 4 step 2 (not a substitute for LLM labeling).",
        "rules": REGEX_RULES,
    }
    (output_dir / "rules.json").write_text(
        json.dumps(rules_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    prompt_md = build_prompt_markdown(brief_path)
    (output_dir / "prompt.md").write_text(prompt_md, encoding="utf-8")
    prompt_sha256 = hashlib.sha256(prompt_md.encode("utf-8")).hexdigest()

    batch_plan = build_batch_plan(docs, batch_size=batch_size)
    (work_dir / "batches_plan.json").write_text(
        json.dumps(
            {
                "batch_size": batch_size,
                "total_documents": len(docs),
                "total_batches": len(batch_plan),
                "backtest_batches": sum(1 for b in batch_plan if b["tier"] == "backtest"),
                "outside_batches": sum(1 for b in batch_plan if b["tier"] == "outside"),
                "batches": batch_plan,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    ids_sha256 = sorted_ids_sha256(str(doc["content_item_id"]) for doc in docs)
    summary = {
        "exported_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "query": {"preprocessing_version": preprocessing_version},
        "document_count": len(docs),
        "content_item_ids_sha256": ids_sha256,
        "backtest_window": {
            "start": format_iso_utc(BACKTEST_WINDOW_START),
            "end": format_iso_utc(BACKTEST_WINDOW_END),
            "count": in_window_count,
        },
        "source_counts": dict(source_counts.most_common()),
        "null_published_at_count": null_published_count,
        "transcript_success_count": transcript_count,
        "regex_prescreen": {
            "any_match_count": any_regex_count,
            "multi_match_count": multi_regex_count,
            "per_label_counts": {label: regex_counts.get(label, 0) for label in REGEX_RULES},
        },
        "batch_size": batch_size,
        "total_batches": len(batch_plan),
        "prompt_version": PROMPT_VERSION,
        "prompt_sha256": prompt_sha256,
    }
    (work_dir / "export_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for exporting the v3 corpus and running regex pre-screening.

    Args:
        argv: Command-line arguments; defaults to `sys.argv[1:]`.

    Returns:
        Exit code (`0` on success, non-zero on failure).
    """

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mongodb-uri",
        default=os.environ.get("GT_MONGODB_URI") or os.environ.get("PROCESSOR_MONGODB_URI"),
        help="Read-only MongoDB URI (defaults to GT_MONGODB_URI or PROCESSOR_MONGODB_URI).",
    )
    parser.add_argument("--database", default="trend_detection", help="MongoDB database name.")
    parser.add_argument("--version", default="v3", help="item_documents preprocessing_version.")
    parser.add_argument("--output", required=True, type=Path, help="Output set directory.")
    parser.add_argument(
        "--brief",
        type=Path,
        default=Path(__file__).resolve().parent / "trend-labels-brief.md",
        help="Path to trend-labels-brief.md.",
    )
    parser.add_argument("--batch-size", type=int, default=50, help="Documents per annotation batch (30-50).")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if not args.mongodb_uri:
        logger.error("MongoDB URI not provided via --mongodb-uri, GT_MONGODB_URI, or PROCESSOR_MONGODB_URI")
        return 1

    with MongoClient(args.mongodb_uri, serverSelectionTimeoutMS=10000) as client:
        db = client[args.database]
        docs = load_v3_corpus(db, preprocessing_version=args.version)

    summary = write_export_artifacts(
        args.output,
        docs,
        brief_path=args.brief,
        batch_size=args.batch_size,
        preprocessing_version=args.version,
    )
    logger.info(
        "exported %d documents (%d in backtest window, %d regex hits) into %s",
        summary["document_count"],
        summary["backtest_window"]["count"],
        summary["regex_prescreen"]["any_match_count"],
        args.output,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
