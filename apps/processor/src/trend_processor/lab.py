"""Experiment lab: copy the processing input into a disposable MongoDB and run processing steps there.

`snapshot` copies the collections Processing reads from the pipeline database into the `lab`
database of a separate MongoDB. `run` replays SELECT_DOCUMENTS through MATCH_TOPICS (and optionally
ANALYZE_TOPICS) for the evaluation time of an existing run, with parameter overrides and several
seeds, and caches UMAP output so sweeps of clustering parameters stay fast. Nothing is ever written
to the pipeline database, and the encoder is only called when explicitly allowed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid7

import numpy as np
from pymongo import ReplaceOne

from trend_processor.config import EmbeddingSettings, LLMSettings, MongoTarget, Settings
from trend_processor.processing.clustering import reduce
from trend_processor.processing.embedding import Embedder, build_embedder
from trend_processor.processing.topic_analysis import TopicAnalyzer, build_analyzer
from trend_processor.steps.analyze_topics import AnalyzeTopicsStep
from trend_processor.steps.base import StepContext, StepError
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.filter_off_query import FilterOffQueryStep
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.ocr import MEDIA_OCR
from trend_processor.storage.processing import (
    COMPOSED_TEXTS,
    EMBEDDINGS,
    QUERY_EMBEDDINGS,
    embedding_id,
    ensure_processing_indexes,
    text_hash,
)

# Re-exported: the lab import and its tests use the shared backfill format.
from trend_processor.transcript_backfill import (  # noqa: F401
    TRANSCRIPT_TOPIC,
    transcript_observation_doc,
)
from trend_processor.transcript_backfill import (
    import_transcripts as backfill_transcripts,
)
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.lab")

LAB_DATABASE = "lab"
LAB_URI_ENV = "LAB_MONGODB_URI"
RUNS = "pipeline_runs"
# media_ocr lets `lab build` fill the OCR part (plan v0.8 3.3); composed_texts carries texts of non-default recipes.
SNAPSHOT_COLLECTIONS = (DOCUMENTS, EMBEDDINGS, QUERY_EMBEDDINGS, OBSERVATIONS, ITEMS, RUNS, MEDIA_OCR, COMPOSED_TEXTS)
COPY_BATCH = 1000


def lab_target(source: MongoTarget, env: Mapping[str, str]) -> MongoTarget:
    """Build the lab MongoDB target and refuse anything that could be the pipeline database.

    Args:
        source: Pipeline database target (read only by the lab).
        env: Environment holding `LAB_MONGODB_URI`.

    Returns:
        Target for database `lab`.

    Raises:
        ValueError: `LAB_MONGODB_URI` is missing or equals the pipeline URI.
    """

    uri = env.get(LAB_URI_ENV, "").strip()
    if not uri:
        raise ValueError(f"{LAB_URI_ENV} is required")
    if uri == source.uri:
        raise ValueError(f"{LAB_URI_ENV} must point to a separate MongoDB, not the pipeline database")
    return MongoTarget(uri=uri, database=LAB_DATABASE, batch_size=source.batch_size, timeout_ms=source.timeout_ms)


def import_embeddings(lab: MongoTarget, pipeline: MongoTarget, identity_key: str) -> dict[str, int]:
    """Copy stored vectors of the current encoder from the lab into the pipeline database (plan v0.6, D2).

    This is the one lab command that writes the pipeline database, and it only adds vectors. A vector depends
    only on the encoder and the analysis text, so a pipeline document without a vector of `identity_key` takes
    the lab vector computed from the same text (`text_sha256`), whatever lab document it belongs to (lab
    documents often have another preprocessing version, so their IDs differ). The copy gets the pipeline
    document's ID, exactly the row EMBED_DOCUMENTS would have written.

    Args:
        lab: Lab database, only read.
        pipeline: Pipeline database; only `document_embeddings` is written.
        identity_key: Encoder identity key of the current embedding settings.

    Returns:
        Counts: `documents`, `already_present`, `imported`, `no_lab_vector` (no lab vector of the same text),
        and `missing_after` (documents EMBED_DOCUMENTS still has to encode).

    Raises:
        ValueError: Both targets are the same database.
        pymongo.errors.PyMongoError: Reading or writing failed.
    """

    if lab.uri == pipeline.uri and lab.database == pipeline.database:
        raise ValueError("the lab and the pipeline database must differ")
    counts = {"documents": 0, "already_present": 0, "imported": 0, "no_lab_vector": 0}
    with connect(pipeline) as pipeline_client, connect(lab) as lab_client:
        pipeline_db, lab_db = pipeline_client[pipeline.database], lab_client[lab.database]
        present = {row["document_id"] for row in pipeline_db[EMBEDDINGS].find({"identity_key": identity_key}, {"document_id": 1}, batch_size=COPY_BATCH)}
        by_text: dict[str, list[str]] = {}
        for row in pipeline_db[DOCUMENTS].find({}, {"analysis_text": 1}, batch_size=COPY_BATCH):
            counts["documents"] += 1
            if row["_id"] in present:
                counts["already_present"] += 1
            else:
                by_text.setdefault(text_hash(row.get("analysis_text") or ""), []).append(row["_id"])
        hashes = sorted(by_text)
        for start in range(0, len(hashes), COPY_BATCH):
            chunk = hashes[start:start + COPY_BATCH]
            vectors: dict[str, dict] = {}
            for row in lab_db[EMBEDDINGS].find({"identity_key": identity_key, "text_sha256": {"$in": chunk}}):
                vectors.setdefault(row["text_sha256"], row)
            operations = []
            for digest in chunk:
                source = vectors.get(digest)
                if source is None:
                    counts["no_lab_vector"] += len(by_text[digest])
                    continue
                for document_id in by_text[digest]:
                    row = {key: value for key, value in source.items() if key not in ("_id", "document_id")}
                    row.update({"document_id": document_id, "imported_from": "lab"})
                    operations.append(ReplaceOne({"_id": embedding_id(document_id, identity_key)}, row, upsert=True))
            if operations:
                pipeline_db[EMBEDDINGS].bulk_write(operations, ordered=False)
                counts["imported"] += len(operations)
        logger.info("embeddings imported", extra={"imported": counts["imported"], "no_lab_vector": counts["no_lab_vector"]})
    counts["missing_after"] = counts["no_lab_vector"]
    return counts


def check_lab_target(target: MongoTarget, source: MongoTarget) -> None:
    """Fail unless a write target is the lab database of a different server.

    Args:
        target: Database the lab writes to.
        source: Pipeline database.

    Raises:
        ValueError: The target is not `lab` or uses the pipeline URI.
    """

    if target.database != LAB_DATABASE or target.uri == source.uri:
        raise ValueError("the lab only writes to database 'lab' on a separate MongoDB")


def snapshot(source: MongoTarget, target: MongoTarget, collections: Sequence[str] = SNAPSHOT_COLLECTIONS) -> dict[str, int]:
    """Replace the lab copy of the collections Processing reads.

    Args:
        source: Pipeline database, only read.
        target: Lab database; its copies of `collections` are dropped and rewritten.
        collections: Collections to copy.

    Returns:
        Copied document count per collection.

    Raises:
        ValueError: The target is not the lab database.
        pymongo.errors.PyMongoError: Reading or writing failed.
    """

    check_lab_target(target, source)
    counts: dict[str, int] = {}
    with connect(source) as source_client, connect(target) as target_client:
        source_db, target_db = source_client[source.database], target_client[target.database]
        for name in collections:
            started = time.perf_counter()
            target_db[name].drop()
            batch: list[dict] = []
            copied = 0
            for document in source_db[name].find({}, batch_size=COPY_BATCH):
                batch.append(document)
                if len(batch) >= COPY_BATCH:
                    target_db[name].insert_many(batch, ordered=False)
                    copied += len(batch)
                    batch = []
            if batch:
                target_db[name].insert_many(batch, ordered=False)
                copied += len(batch)
            counts[name] = copied
            logger.info("collection copied", extra={"collection": name, "documents": copied,
                                                    "seconds": round(time.perf_counter() - started, 1)})
        ensure_indexes(target_db)
        ensure_processing_indexes(target_db)
    return counts


def parse_overrides(pairs: Sequence[str]) -> dict[str, object]:
    """Parse `key=value` overrides; values are JSON when possible, dotted keys reach nested parameters.

    Args:
        pairs: Strings such as `min_cluster_size=120`, `query_relevance_min=null`, `score.n_star=8`.

    Returns:
        Override per dotted key.

    Raises:
        ValueError: A pair has no `=` or an empty key.
    """

    overrides: dict[str, object] = {}
    for pair in pairs:
        key, separator, raw = pair.partition("=")
        if not separator or not key.strip():
            raise ValueError(f"override must look like key=value: {pair!r}")
        try:
            value: object = json.loads(raw)
        except json.JSONDecodeError:
            value = raw
        overrides[key.strip()] = value
    return overrides


def apply_overrides(base: Mapping[str, object], overrides: Mapping[str, object]) -> ProcessingParameters:
    """Apply overrides to stored run parameters and validate the result.

    Args:
        base: Parameters stored in a pipeline run.
        overrides: Override per dotted key.

    Returns:
        Validated parameters.

    Raises:
        ValueError: An override names an unknown parameter or produces invalid parameters.
    """

    merged = json.loads(json.dumps(_aware(dict(base)), default=_json_default))
    for dotted, value in overrides.items():
        node = merged
        *parents, leaf = dotted.split(".")
        for part in parents:
            if not isinstance(node.get(part), dict):
                raise ValueError(f"unknown parameter group {part!r} in {dotted!r}")
            node = node[part]
        node[leaf] = value
    return ProcessingParameters.model_validate(merged)


class CachingReducer:
    """UMAP reduction cached on disk by input vectors and UMAP parameters.

    The key hashes the vector bytes, so it changes whenever the selected documents, their order or
    the encoder change; HDBSCAN and merge parameters are not part of it.
    """

    def __init__(self, directory: Path, reducer: Callable[[np.ndarray, ProcessingParameters], np.ndarray] = reduce) -> None:
        """Remember where to cache and how to reduce.

        Args:
            directory: Cache directory (created on demand).
            reducer: Underlying reduction.
        """

        self._directory = directory
        self._reducer = reducer
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(embeddings: np.ndarray, params: ProcessingParameters) -> str:
        """Return the cache key of one reduction.

        Args:
            embeddings: Input matrix.
            params: Run parameters (UMAP neighbors, components and seed are used).

        Returns:
            Hex key.
        """

        digest = hashlib.sha256(np.ascontiguousarray(embeddings, dtype=np.float32).tobytes())
        digest.update(json.dumps({"shape": list(embeddings.shape), "neighbors": params.umap_neighbors,
                                  "components": params.umap_components, "seed": params.seed,
                                  "reduction": params.reduction or "umap"}, sort_keys=True).encode())
        return digest.hexdigest()[:32]

    def __call__(self, embeddings: np.ndarray, params: ProcessingParameters) -> np.ndarray:
        """Return the cached reduction or compute and store it.

        Args:
            embeddings: Input matrix.
            params: Run parameters.

        Returns:
            Reduced matrix.
        """

        path = self._directory / f"{self.key(embeddings, params)}.npy"
        if path.exists():
            self.hits += 1
            return np.load(path)
        self.misses += 1
        reduced = self._reducer(embeddings, params)
        self._directory.mkdir(parents=True, exist_ok=True)
        np.save(path, reduced)
        return reduced


def lab_run_document(base: Mapping[str, object], *, run_id: str, name: str, seed: int | None,
                     overrides: Mapping[str, object], params: ProcessingParameters, version: str,
                     evaluated_at: datetime | None = None) -> dict:
    """Describe one lab run in `pipeline_runs`, so the ground-truth scorer can read it.

    Args:
        base: Pipeline run whose evaluation time is replayed.
        run_id: New run ID.
        name: Experiment name shared by its seeds.
        seed: Seed of this run, or None when the base seed is kept.
        overrides: Overrides given on the command line.
        params: Effective parameters.
        version: Document version selected.
        evaluated_at: Evaluation time replayed; None keeps the base run's time.

    Returns:
        Run document.
    """

    return {"_id": run_id, "command_id": run_id, "kind": "EVALUATE", "trigger": "LAB", "status": "COMPLETED",
            "evaluated_at": evaluated_at or base["evaluated_at"], "parameters": params.model_dump(mode="python"),
            "preprocessing_version": version, "steps": [],
            "lab": {"name": name, "seed": seed, "base_run": base["_id"], "overrides": dict(overrides),
                    "created_at": datetime.now(timezone.utc)}}


@dataclass(frozen=True)
class LabRunOptions:
    """What one `lab run` replays.

    Attributes:
        base_run: Pipeline run (copied by `snapshot`) whose evaluation time and parameters are used.
        name: Experiment name.
        seeds: Seeds to run; empty keeps the base seed.
        overrides: Parameter overrides.
        version: Document version to select.
        allow_embed: Allow calling the encoder for documents without a vector.
        analyze: Also run ANALYZE_TOPICS (calls the LLM).
        evaluated_at: Evaluation time to replay instead of the base run's (backtest series); timezone-aware.
    """

    base_run: str
    name: str
    seeds: tuple[int, ...] = ()
    overrides: Mapping[str, object] | None = None
    version: str = ""
    allow_embed: bool = False
    analyze: bool = False
    evaluated_at: datetime | None = None


def run_experiment(settings: Settings, options: LabRunOptions, reducer: CachingReducer, *,
                   embedder_factory: Callable[[EmbeddingSettings], Embedder] | None = None,
                   analyzer_factory: Callable[[LLMSettings], TopicAnalyzer] = build_analyzer) -> list[dict]:
    """Replay the Processing steps in the lab database once per seed.

    Args:
        settings: Settings whose MongoDB target is the lab database.
        options: What to replay.
        reducer: Cached UMAP reduction shared by all runs.
        embedder_factory: Encoder factory used with `options.allow_embed` (default: the configured encoder).
        analyzer_factory: LLM analyzer factory used with `options.analyze`.

    Returns:
        One record per run: run ID, seed, counts per step and duration.

    Raises:
        ValueError: The base run is missing or an override is invalid.
        StepError: A step failed, e.g. `EMBEDDING_DISABLED_IN_LAB` when vectors are missing.
    """

    from trend_processor.preprocessing.compose import PREPROCESSING_VERSION

    version = options.version or PREPROCESSING_VERSION
    overrides = dict(options.overrides or {})
    with connect(settings.mongo) as client:
        runs = client[settings.mongo.database][RUNS]
        base = runs.find_one({"_id": options.base_run})
        if base is None or base.get("evaluated_at") is None or not base.get("parameters"):
            raise ValueError(f"base run {options.base_run} is missing from the lab copy; run `lab snapshot` first")
        evaluated_at = options.evaluated_at or _aware(base["evaluated_at"])
        records = []
        for seed in options.seeds or (None,):
            effective = {**overrides, **({"seed": seed} if seed is not None else {})}
            params = apply_overrides(base["parameters"], effective)
            run_id = str(uuid7())
            runs.insert_one(lab_run_document(base, run_id=run_id, name=options.name, seed=seed, overrides=overrides,
                                             params=params, version=version, evaluated_at=evaluated_at))
            records.append(_replay(settings, options, reducer, run_id, seed, version, evaluated_at, params,
                                   embedder_factory, analyzer_factory))
    return records


def _replay(settings: Settings, options: LabRunOptions, reducer: CachingReducer, run_id: str, seed: int | None,
            version: str, evaluated_at: datetime, params: ProcessingParameters,
            embedder_factory: Callable[[EmbeddingSettings], Embedder] | None,
            analyzer_factory: Callable[[LLMSettings], TopicAnalyzer]) -> dict:
    """Run the steps of one lab run and return its record."""

    def forbid_encoder(_settings: EmbeddingSettings) -> Embedder:
        raise StepError("EMBEDDING_DISABLED_IN_LAB", "Some selected documents have no vector; rerun with --allow-embed.")

    def progress(counts: dict[str, int]) -> None:
        print(json.dumps({"run_id": run_id, "progress": counts}), file=sys.stderr, flush=True)

    job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(),
                                         "parameters": params.model_dump(mode="json")})
    context = StepContext(job_id=str(uuid7()), run_id=run_id, report_progress=progress)
    encoder = (embedder_factory or build_embedder) if options.allow_embed else forbid_encoder
    # A gated compose recipe encodes document parts in SELECT_DOCUMENTS, so it follows --allow-embed too.
    steps = [("SELECT_DOCUMENTS", SelectDocumentsStep(settings, version, embedder_factory=encoder)),
             ("EMBED_DOCUMENTS", EmbedDocumentsStep(settings, encoder)),
             ("FILTER_OFF_QUERY", FilterOffQueryStep(settings)),
             ("CLUSTER_DOCUMENTS", ClusterDocumentsStep(settings, reducer)),
             ("MATCH_TOPICS", MatchTopicsStep(settings))]
    if options.analyze:
        steps.append(("ANALYZE_TOPICS", AnalyzeTopicsStep(settings, analyzer_factory)))
    started = time.perf_counter()
    counts = {}
    for name, step in steps:
        counts[name] = step(job_input, context).counts
    record = {"run_id": run_id, "name": options.name, "seed": seed, "version": version,
              "evaluated_at": evaluated_at.isoformat(), "counts": counts,
              "seconds": round(time.perf_counter() - started, 1)}
    logger.info("lab run finished", extra={"run_id": run_id, "lab_name": options.name, "seed": seed, "seconds": record["seconds"]})
    return record


def series_overrides(overrides: Mapping[str, object], name: str) -> dict[str, object]:
    """Give a backtest series its own topic namespace unless the overrides already set one.

    Lab experiments share one `topics` collection; without a namespace a series replaying past times
    would match topics that other experiments created (often at later times).

    Args:
        overrides: Parsed `--set` overrides.
        name: Series name.

    Returns:
        Overrides with `topic_namespace` set.
    """

    return {"topic_namespace": name, **overrides}


def evaluation_series(start: datetime, end: datetime, step: timedelta) -> list[datetime]:
    """Return the evaluation times of a backtest series, `start` to `end` inclusive.

    Args:
        start: First time (timezone-aware).
        end: Last time, included when it falls on a step.
        step: Spacing, e.g. the trend window.

    Returns:
        Times in increasing order.

    Raises:
        ValueError: Naive times, a non-positive step, or end before start.
    """

    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("series times must include a timezone")
    if step <= timedelta(0) or end < start:
        raise ValueError("series needs a positive step and end >= start")
    times, moment = [], start
    while moment <= end:
        times.append(moment)
        moment += step
    return times


def evaluate_runs(settings: Settings, run_ids: Sequence[str], overrides: Mapping[str, object] | None = None, *,
                  analyze: bool = False, analyzer_factory: Callable[[LLMSettings], TopicAnalyzer] = build_analyzer,
                  trend_analyzer_factory: Callable[[LLMSettings], object] | None = None, analyze_trends: bool = True) -> list[dict]:
    """Run EVALUATE_TRENDS over lab runs in time order, writing topic observations and trends into the lab.

    A `lab run --from/--to` series stops at MATCH_TOPICS; this replays trend detection and the
    lifecycle on top of it, as the pipeline would have done every 6 hours. The runs' stored
    parameters are kept except detection, which takes the worker's current defaults unless overridden,
    so a series made before a detection change shows the current method.

    Args:
        settings: Settings whose MongoDB target is the lab database.
        run_ids: Lab runs of a series, in any order.
        overrides: Overrides per dotted key, e.g. `{"detection.z_threshold": 5}`.
        analyze: Also run ANALYZE_TOPICS before and ANALYZE_TRENDS after each evaluation (calls the LLM),
            as the pipeline does.
        analyzer_factory: Topic LLM analyzer factory used with `analyze`.
        trend_analyzer_factory: Trend LLM analyzer factory used with `analyze`; defaults to OpenAI.
        analyze_trends: With `analyze`, also run ANALYZE_TRENDS; False re-analyzes topics only (e.g. after a
            topic prompt change), which spares the trend LLM calls.

    Returns:
        One record per run: run ID, evaluation time, EVALUATE_TRENDS counters and, with `analyze`,
        ANALYZE_TOPICS and ANALYZE_TRENDS counters.

    Raises:
        ValueError: A run is missing or has no parameters.
    """

    from trend_processor.processing.trend_analysis import build_trend_analyzer
    from trend_processor.steps.analyze_trends import AnalyzeTrendsStep
    from trend_processor.steps.evaluate_trends import EvaluateTrendsStep
    from trend_processor.worker.schemas import DetectionParameters

    with connect(settings.mongo) as client:
        runs = list(client[settings.mongo.database][RUNS].find({"_id": {"$in": list(run_ids)}}, projection={"evaluated_at": 1, "parameters": 1}))
    if len(runs) != len(set(run_ids)) or any(not run.get("parameters") or run.get("evaluated_at") is None for run in runs):
        raise ValueError("every run must exist in the lab with an evaluation time and parameters")
    step = EvaluateTrendsStep(settings)
    analyzer = AnalyzeTopicsStep(settings, analyzer_factory) if analyze else None
    trend_analyzer = AnalyzeTrendsStep(settings, trend_analyzer_factory or build_trend_analyzer) if analyze and analyze_trends else None
    records = []
    for run in sorted(runs, key=lambda row: _aware(row["evaluated_at"])):
        base = {**run["parameters"], "detection": DetectionParameters().model_dump(mode="python")}
        params = apply_overrides(base, overrides or {})
        evaluated_at = _aware(run["evaluated_at"])
        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(),
                                             "parameters": params.model_dump(mode="json")})
        context = StepContext(job_id=str(uuid7()), run_id=run["_id"])
        analysis = analyzer(job_input, context).counts if analyzer else None
        result = step(job_input, context)
        trend_analysis = trend_analyzer(job_input, context).counts if trend_analyzer else None
        records.append({"run_id": run["_id"], "evaluated_at": evaluated_at.isoformat(), "counts": result.counts,
                        "analysis": analysis, "trend_analysis": trend_analysis})
        logger.info("lab trends evaluated", extra={"run_id": run["_id"], "counts": result.counts, "trend_analysis": trend_analysis})
    return records


def build_documents(settings: Settings, base_run: str, version: str, since: datetime | None = None) -> dict[str, int]:
    """Build documents of one version, in the lab, for every item published in the window of a base run.

    The item set is taken from documents of any version published in `[T - cluster window, T]`, so a
    new version covers exactly the population the base run clustered.

    Args:
        settings: Settings whose MongoDB target is the lab database.
        base_run: Pipeline run whose evaluation time and cluster window define the items.
        version: Document version to build (see `compose.VERSION_OPTIONS`).
        since: Earlier start of the item window, for backtest series that replay times before the base run.

    Returns:
        Build counters (documents written, flags, removed hashtags, borrowed transcripts) and the item count.

    Raises:
        ValueError: The base run is missing or the version is unknown.
    """

    from datetime import timedelta

    from trend_processor.preprocessing.compose import options_for
    from trend_processor.steps.build_documents import build_partition, ocr_identity_key
    from trend_processor.storage.observations import (
        channel_ocr_signatures,
        channel_signatures,
    )

    options_for(version)
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        base = db[RUNS].find_one({"_id": base_run})
        if base is None or base.get("evaluated_at") is None or not base.get("parameters"):
            raise ValueError(f"base run {base_run} is missing from the lab copy; run `lab snapshot` first")
        end = base["evaluated_at"]
        start = end - timedelta(hours=int(base["parameters"]["cluster_window_hours"]))
        if since is not None:
            start = min(start, since)
        item_ids = sorted(db[DOCUMENTS].distinct("content_item_id", {"published_at": {"$gte": start, "$lte": end}}))
        signatures = channel_signatures(db[OBSERVATIONS], item_ids)
        ocr_key = ocr_identity_key(settings)
        ocr_signatures = channel_ocr_signatures(db[OBSERVATIONS], db[MEDIA_OCR], item_ids, ocr_key) if ocr_key else {}
    started = time.perf_counter()
    counts = next(build_partition(item_ids, target=settings.mongo, version=version, run_id=f"lab-build-{uuid7()}",
                                  signatures=signatures, ocr_identity_key=ocr_key, ocr_signatures=ocr_signatures))
    logger.info("lab documents built", extra={"counts": {"items": len(item_ids), **counts},
                                               "seconds": round(time.perf_counter() - started, 1)})
    return {"items": len(item_ids), **counts}


def import_transcripts(settings: Settings, path: Path) -> dict[str, int]:
    """Add backfilled transcripts to the lab as synthetic observations (see `transcript_backfill`).

    Args:
        settings: Settings whose MongoDB target is the lab database.
        path: Raw-event JSON Lines with `content.transcript` (the transcript backfill output).

    Returns:
        Counters of `transcript_backfill.import_transcripts`.
    """

    counts = backfill_transcripts(settings.mongo, path, ingest_run_id="lab-import-transcripts")
    logger.info("lab transcripts imported", extra={"counts": counts})
    return counts


def ocr_items(settings: Settings, base_run: str, *, limit: int, item_ids: Sequence[str] = (),
              engine_factory: Callable | None = None, reader_factory: Callable | None = None) -> dict[str, int]:
    """OCR the images of a few items of a base run's window, in the lab only.

    Args:
        settings: Settings whose MongoDB target is the lab database; `ocr` and `media` must be configured.
        base_run: Pipeline run whose window bounds the items.
        limit: Maximum number of items whose images are read.
        item_ids: Preferred items (e.g. the labeled sample); others with images fill up to `limit`.
        engine_factory: OCR engine factory (default: the configured Modal app).
        reader_factory: Image reader factory (default: MinIO).

    Returns:
        Counters of the selected items and the images read.

    Raises:
        ValueError: The base run is missing, or OCR or image access is not configured.
    """

    from datetime import timedelta

    from trend_processor.preprocessing.selection import latest_observation
    from trend_processor.processing.ocr import build_ocr, identity_of
    from trend_processor.steps.extract_ocr import extract_images, pending_images
    from trend_processor.storage.media import S3MediaReader
    from trend_processor.storage.observations import observations_by_item
    from trend_processor.storage.ocr import item_images

    if settings.ocr is None or settings.media is None:
        raise ValueError("lab ocr needs OCR_* and MEDIA_S3_ENDPOINT/PROCESSOR_MEDIA_* settings")
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        base = db[RUNS].find_one({"_id": base_run})
        if base is None or base.get("evaluated_at") is None or not base.get("parameters"):
            raise ValueError(f"base run {base_run} is missing from the lab copy; run `lab snapshot` first")
        end = base["evaluated_at"]
        start = end - timedelta(hours=int(base["parameters"]["cluster_window_hours"]))
        window = set(db[DOCUMENTS].distinct("content_item_id", {"published_at": {"$gte": start, "$lte": end}}))
        candidates = [item for item in item_ids if item in window] + sorted(window - set(item_ids))
        chosen: list[str] = []
        for offset in range(0, len(candidates), COPY_BATCH):
            grouped = observations_by_item(db[OBSERVATIONS], candidates[offset:offset + COPY_BATCH])
            for item in candidates[offset:offset + COPY_BATCH]:
                if item in grouped and item_images(latest_observation(grouped[item])) and len(chosen) < limit:
                    chosen.append(item)
            if len(chosen) >= limit:
                break
        identity = identity_of(settings.ocr)
        images, cached = pending_images(db, chosen, identity.key, settings.mongo.batch_size)
        engine = (engine_factory or build_ocr)(settings.ocr)
        reader = (reader_factory or S3MediaReader)(settings.media)
        counts = extract_images(db, images, engine, reader, chunk_size=settings.ocr.chunk_size, run_id=f"lab-ocr-{uuid7()}")
    return {"items": len(chosen), "preferred_items": sum(item in set(item_ids) for item in chosen), "images_cached": cached, **counts}


def lab_settings(settings: Settings, target: MongoTarget) -> Settings:
    """Return settings that point every step at the lab database.

    Args:
        settings: Settings read from the environment (pipeline database).
        target: Lab target from `lab_target`.

    Returns:
        Settings with the lab MongoDB target.

    Raises:
        ValueError: The target is not the lab database.
    """

    check_lab_target(target, settings.mongo)
    return replace(settings, mongo=target)


def _aware(value: object) -> object:
    """Mark naive datetimes read from MongoDB as UTC, recursively."""

    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, dict):
        return {key: _aware(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_aware(item) for item in value]
    return value


def _json_default(value: object) -> str:
    """Serialize datetimes when copying parameters through JSON."""

    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"cannot serialize {type(value).__name__}")
