"""SELECT_DOCUMENTS: freeze the documents that take part in Processing at T."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from functools import partial

import numpy as np
from pymongo import ASCENDING, UpdateOne
from pymongo.database import Database
from trend_contracts.compose_recipes import ComposeRecipe, load_recipes

from trend_processor.config import EmbeddingSettings, MongoTarget, Settings
from trend_processor.preprocessing.cleaning import EXCLUDING_FLAGS, junk_flags
from trend_processor.preprocessing.compose import (
    PREPROCESSING_VERSION,
    SHORT_TEXT_CHARS,
    CleanParts,
    _fit,
    compose_parts,
)
from trend_processor.processing.embedding import Embedder, build_embedder, identity_of
from trend_processor.spark import SparkProvider
from trend_processor.steps.base import StepContext, StepError, StepResult
from trend_processor.steps.batching import chunked, merge_counts, slice_count
from trend_processor.steps.embed_documents import require_embedding
from trend_processor.storage.mongo import DOCUMENTS, connect
from trend_processor.storage.processing import (
    COMPOSED_TEXTS,
    QUERY_EMBEDDINGS,
    RUN_DOCUMENTS,
    EligibleDocument,
    eligible_documents,
    excluded_flag_counts,
    load_query_embeddings,
    population_filter,
    stored_queries,
    text_hash,
    write_query_embeddings,
    write_run_documents,
)
from trend_processor.worker.schemas import JobInput

logger = logging.getLogger("trend_processor.steps.select_documents")
BATCH = 1000


def select_partition(
    document_ids: Iterable[str],
    *,
    target: MongoTarget,
    run_id: str,
    evaluated_at: datetime,
    namespace: str | None,
) -> Iterator[dict[str, int]]:
    """Filter one Spark partition of candidate documents by junk flags and write eligible rows to `run_documents`.

    Args:
        document_ids: Candidate document IDs assigned to this partition.
        target: MongoDB connection target opened inside the worker.
        run_id: Run that owns the selection.
        evaluated_at: Evaluation time T.
        namespace: Topic namespace of the run; None for live runs.

    Returns:
        Single-element iterator yielding `documents_selected` and `documents_excluded_<flag>` counters.
    """

    ids = list(document_ids)
    excluded = dict.fromkeys(EXCLUDING_FLAGS, 0)
    selected = 0
    if not ids:
        yield {"documents_selected": 0, **{f"documents_excluded_{name}": 0 for name in EXCLUDING_FLAGS}}
        return
    with connect(target) as client:
        db = client[target.database]
        projection = {"content_item_id": 1, "source": 1, "channel": 1, "published_at": 1, "flags": 1}
        for batch in chunked(ids, BATCH):
            rows_to_write: list[dict] = []
            for row in db[DOCUMENTS].find({"_id": {"$in": batch}}, projection=projection):
                flags = row.get("flags") or {}
                is_excluded = False
                for name in EXCLUDING_FLAGS:
                    if flags.get(name) is True:
                        excluded[name] += 1
                        is_excluded = True
                if not is_excluded:
                    rows_to_write.append({
                        "_id": f"{run_id}:{row['_id']}",
                        "run_id": run_id,
                        "document_id": row["_id"],
                        "content_item_id": row["content_item_id"],
                        "source": row["source"],
                        "channel": row.get("channel"),
                        "published_at": row["published_at"],
                        "namespace": namespace,
                        "evaluated_at": evaluated_at,
                        "excluded_reason": None,
                        "query_relevance": None,
                        "cluster_label": None,
                        "topic_id": None,
                        "assigned_by": None,
                    })
            if rows_to_write:
                db[RUN_DOCUMENTS].insert_many(rows_to_write, ordered=False)
                selected += len(rows_to_write)
    yield {"documents_selected": selected, **{f"documents_excluded_{name}": count for name, count in excluded.items()}}


class SelectDocumentsStep:
    """Apply the rule filters (version, junk flags, cluster window) once and store the result per run.

    Later steps read `run_documents` instead of re-querying `item_documents`, so every step of a run
    and every retry sees the same input. The default compose recipe uses the stored `analysis_text`;
    any other recipe composes each document from its cleaned parts here (ADR-0035).
    """

    def __init__(self, settings: Settings, version: str = PREPROCESSING_VERSION,
                 embedder_factory: Callable[[EmbeddingSettings], Embedder] = build_embedder,
                 spark: SparkProvider | None = None) -> None:
        """Wire dependencies.

        Args:
            settings: Processor settings.
            version: Document version to select; experiments compare versions, the worker uses its own.
            embedder_factory: Builds the encoder for a recipe's similarity gate; tests inject a fake.
            spark: Optional shared Spark session provider; when set, default-recipe selection runs on Spark.
        """

        self._settings = settings
        self._version = version
        self._factory = embedder_factory
        self._spark = spark
        self._embedders: dict[EmbeddingSettings, Embedder] = {}

    def __call__(self, job_input: JobInput, context: StepContext) -> StepResult:
        """Select eligible documents of the cluster window ending at T.

        Args:
            job_input: Evaluation time and parameters.
            context: Job context.

        Returns:
            Counters `documents_selected` and `documents_excluded_<flag>` for every excluding flag (only documents built
            before junk stopped being stored carry flags); a
            non-default recipe adds `documents_missing_parts`, `composed_texts_written` and, with a gate,
            `gate_checked_<part>` and `gate_dropped_<part>`.
        """

        params, evaluated_at = job_input.parameters, job_input.evaluated_at
        start = evaluated_at - timedelta(hours=params.cluster_window_hours)
        recipe = load_recipes().get(params.compose_recipe)
        target = self._settings.mongo
        with connect(target) as client:
            db = client[target.database]
            population, population_counts = population_filter(db, version=self._version, start=start, end=evaluated_at,
                                                              sources=params.data_sources, seed_only=params.discovery_scope == "seed_only")
            if recipe.name == load_recipes().default:
                if self._spark is not None:
                    candidate_ids = [
                        row["_id"]
                        for row in db[DOCUMENTS].find(
                            {"preprocessing_version": self._version, "published_at": {"$gte": start, "$lte": evaluated_at}, **(population or {})},
                            projection={"_id": 1},
                        ).sort("_id", ASCENDING)
                    ]
                    db[RUN_DOCUMENTS].delete_many({"run_id": context.run_id})
                    context.checkpoint()
                    if candidate_ids:
                        with self._spark.job(context.job_id) as spark:
                            slices = slice_count(len(candidate_ids), spark.sparkContext.defaultParallelism)
                            parts = spark.sparkContext.parallelize(candidate_ids, slices).mapPartitions(
                                partial(select_partition, target=target, run_id=context.run_id,
                                        evaluated_at=evaluated_at, namespace=params.topic_namespace)
                            ).collect()
                        merged = merge_counts(parts)
                        selected = merged["documents_selected"]
                        excluded = {name: merged.get(f"documents_excluded_{name}", 0) for name in EXCLUDING_FLAGS}
                    else:
                        selected = 0
                        excluded = dict.fromkeys(EXCLUDING_FLAGS, 0)
                    extra: dict[str, int] = {}
                else:
                    documents = eligible_documents(db, version=self._version, start=start, end=evaluated_at, population=population)
                    context.checkpoint()
                    selected = write_run_documents(db[RUN_DOCUMENTS], documents, run_id=context.run_id, evaluated_at=evaluated_at,
                                                   namespace=params.topic_namespace)
                    excluded = excluded_flag_counts(db, version=self._version, start=start, end=evaluated_at, population=population)
                    extra = {}
            else:
                documents, excluded, extra = self._compose(db, recipe, job_input, start, context, population)
                context.checkpoint()
                selected = write_run_documents(db[RUN_DOCUMENTS], documents, run_id=context.run_id, evaluated_at=evaluated_at,
                                               composed=True, namespace=params.topic_namespace)
        counts = {"documents_selected": selected, **{f"documents_excluded_{name}": count for name, count in excluded.items()},
                  **population_counts, **extra}
        logger.info("documents selected", extra={"run_id": context.run_id, "step": "SELECT_DOCUMENTS", "recipe": recipe.name,
                                                 "counts": counts})
        return StepResult(counts, {"preprocessing_version": self._version, "compose_recipe": recipe.name,
                                  "data_sources": params.data_sources, "discovery_scope": params.discovery_scope})

    def _compose(self, db: Database, recipe: ComposeRecipe, job_input: JobInput, start: datetime,
              context: StepContext, population: dict | None = None) -> tuple[list[EligibleDocument], dict[str, int], dict[str, int]]:
        """Compose every document of the window with a non-default recipe and apply the junk rules to the result.

        Args:
            db: Processor database.
            recipe: Compose recipe of the run.
            job_input: Evaluation time and parameters.
            start: Start of the cluster window.
            context: Job context.
            population: Additional source and discovery population query.

        Returns:
            Eligible documents ordered by ID, excluded counts per flag, and recipe counters.

        Raises:
            StepError: `DOCUMENTS_MISSING_PARTS` when the window has documents but none of them has parts.
        """

        rows = list(db[DOCUMENTS].find(
            {"preprocessing_version": self._version, "published_at": {"$gte": start, "$lte": job_input.evaluated_at}, **(population or {})},
            projection={"content_item_id": 1, "source": 1, "channel": 1, "published_at": 1, "parts": 1}).sort("_id", ASCENDING))
        extra: Counter[str] = Counter()
        loaded = []
        for row in rows:
            if row.get("parts") is None:
                # Built before parts existed; a REPROCESS adds them (ADR-0035).
                extra["documents_missing_parts"] += 1
                continue
            loaded.append((row, CleanParts.from_document(row["parts"])))
        if rows and not loaded:
            # Every document predates parts: selecting nothing would let the run "complete" on an empty window.
            raise StepError("DOCUMENTS_MISSING_PARTS",
                            f"Recipe {recipe.name} needs document parts, but none of the {len(rows)} documents of the window have them; "
                            "run a REPROCESS first (ADR-0035).")
        skips = self._gate(db, recipe, loaded, job_input, context, extra) if recipe.gate else {}
        excluded = dict.fromkeys(EXCLUDING_FLAGS, 0)
        documents = []
        for row, parts in loaded:
            text = compose_parts(parts, recipe.parts, recipe.part_chars, recipe.total_chars, skips.get(row["_id"], frozenset())).text
            junk = junk_flags(row["source"], row.get("channel"), text)
            flags = {"empty_text": not text, "short_text": 0 < len(text) < SHORT_TEXT_CHARS, "bot_author": junk.bot_author,
                     "reply": junk.reply, "low_content": junk.low_content}
            for name, value in flags.items():
                excluded[name] += value
            if not any(flags.values()):
                documents.append(EligibleDocument(row["_id"], row["content_item_id"], row["source"], row["published_at"], text, row.get("channel")))
        extra["composed_texts_written"] = self._store_texts(db, documents)
        return documents, excluded, dict(extra)

    @staticmethod
    def _store_texts(db: Database, documents: list[EligibleDocument]) -> int:
        """Store composed texts, once per distinct text.

        Returns:
            Number of texts written (texts stored by earlier runs are reused).
        """

        by_hash = {text_hash(document.text): document.text for document in documents}
        current: set[str] = set()
        for chunk in chunked(sorted(by_hash), BATCH):
            current |= {row["_id"] for row in db[COMPOSED_TEXTS].find({"_id": {"$in": chunk}}, projection={"_id": 1})}
        operations = [UpdateOne({"_id": digest}, {"$set": {"text": text, "created_at": datetime.now(timezone.utc)}}, upsert=True)
                      for digest, text in by_hash.items() if digest not in current]
        for chunk in chunked(operations, BATCH):
            db[COMPOSED_TEXTS].bulk_write(chunk, ordered=False)
        return len(operations)

    def _gate(self, db: Database, recipe: ComposeRecipe, loaded: list[tuple[dict, CleanParts]], job_input: JobInput,
              context: StepContext, extra: Counter[str]) -> dict[str, frozenset[str]]:
        """Decide per document which gated parts are left out: those whose cosine to the rest is below tau.

        The rest is the document composed without the gated parts; when it is shorter than `min_head_chars` the
        part is kept unchecked (short TikTok captions rely on the transcript). Vectors go through the content-keyed
        `query_embeddings` store, so a rerun or another recipe with the same texts encodes nothing again.

        Returns:
            Parts to skip per document ID.
        """

        gate = recipe.gate
        if gate is None:
            return {}
        checks: list[tuple[str, str, str, str]] = []
        for row, parts in loaded:
            gated = [name for name in gate.parts if name in recipe.parts and parts.get(name)]
            if not gated:
                continue
            head = compose_parts(parts, recipe.parts, recipe.part_chars, recipe.total_chars, frozenset(gate.parts)).text
            if len(head) < gate.min_head_chars:
                continue
            for name in gated:
                piece, _ = _fit(parts.get(name), recipe.part_chars.get(name), None)
                if piece:
                    checks.append((row["_id"], name, head, piece))
                    extra[f"gate_checked_{name}"] += 1
        if not checks:
            return {}
        vectors = self._vectors(db, sorted({text for _, _, head, piece in checks for text in (head, piece)}), job_input, context)
        skips: dict[str, set[str]] = {}
        for document_id, name, head, piece in checks:
            if float(np.dot(vectors[head], vectors[piece])) < gate.tau:
                skips.setdefault(document_id, set()).add(name)
                extra[f"gate_dropped_{name}"] += 1
        return {document_id: frozenset(names) for document_id, names in skips.items()}

    def _vectors(self, db: Database, texts: list[str], job_input: JobInput, context: StepContext) -> dict[str, np.ndarray]:
        """Return unit vectors of texts, encoding only those not stored yet.

        Returns:
            Normalized vector per text.
        """

        embedding = require_embedding(self._settings, job_input.parameters)
        identity = identity_of(embedding)
        stored = stored_queries(db[QUERY_EMBEDDINGS], texts, identity.key)
        missing = [text for text in texts if text not in stored]
        for chunk in chunked(missing, embedding.chunk_size):
            context.checkpoint()
            encoded = self._embedder(embedding).encode(chunk)
            write_query_embeddings(db[QUERY_EMBEDDINGS], zip(chunk, encoded, strict=True), identity=asdict(identity),
                                   identity_key=identity.key, run_id=context.run_id, created_at=datetime.now(timezone.utc))
        loaded = load_query_embeddings(db[QUERY_EMBEDDINGS], texts, identity.key)
        return {text: vector / (np.linalg.norm(vector) or 1.0) for text, vector in loaded.items()}

    def _embedder(self, settings: EmbeddingSettings) -> Embedder:
        """Return the cached encoder of these settings."""

        if settings not in self._embedders:
            self._embedders[settings] = self._factory(settings)
        return self._embedders[settings]
