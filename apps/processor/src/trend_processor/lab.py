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
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid5, uuid7

import numpy as np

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
from trend_processor.storage.mongo import DOCUMENTS, ITEMS, OBSERVATIONS, connect, ensure_indexes
from trend_processor.storage.processing import EMBEDDINGS, QUERY_EMBEDDINGS, ensure_processing_indexes
from trend_processor.worker.schemas import JobInput, ProcessingParameters

logger = logging.getLogger("trend_processor.lab")

LAB_DATABASE = "lab"
LAB_URI_ENV = "LAB_MONGODB_URI"
RUNS = "pipeline_runs"
SNAPSHOT_COLLECTIONS = (DOCUMENTS, EMBEDDINGS, QUERY_EMBEDDINGS, OBSERVATIONS, ITEMS, RUNS)
COPY_BATCH = 1000
TRANSCRIPT_TOPIC = "backfill-transcripts"
TRANSCRIPT_NAMESPACE = UUID("5b1e8f63-2f1d-4c64-9a52-6c7ad0a1e2f4")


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
                                  "components": params.umap_components, "seed": params.seed}, sort_keys=True).encode())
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
                     overrides: Mapping[str, object], params: ProcessingParameters, version: str) -> dict:
    """Describe one lab run in `pipeline_runs`, so the ground-truth scorer can read it.

    Args:
        base: Pipeline run whose evaluation time is replayed.
        run_id: New run ID.
        name: Experiment name shared by its seeds.
        seed: Seed of this run, or None when the base seed is kept.
        overrides: Overrides given on the command line.
        params: Effective parameters.
        version: Document version selected.

    Returns:
        Run document.
    """

    return {"_id": run_id, "command_id": run_id, "kind": "EVALUATE", "trigger": "LAB", "status": "COMPLETED",
            "evaluated_at": base["evaluated_at"], "parameters": params.model_dump(mode="python"),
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
    """

    base_run: str
    name: str
    seeds: tuple[int, ...] = ()
    overrides: Mapping[str, object] | None = None
    version: str = ""
    allow_embed: bool = False
    analyze: bool = False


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
        evaluated_at = _aware(base["evaluated_at"])
        records = []
        for seed in options.seeds or (None,):
            effective = {**overrides, **({"seed": seed} if seed is not None else {})}
            params = apply_overrides(base["parameters"], effective)
            run_id = str(uuid7())
            runs.insert_one(lab_run_document(base, run_id=run_id, name=options.name, seed=seed, overrides=overrides,
                                             params=params, version=version))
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
    steps = [("SELECT_DOCUMENTS", SelectDocumentsStep(settings, version)),
             ("EMBED_DOCUMENTS", EmbedDocumentsStep(settings, (embedder_factory or build_embedder) if options.allow_embed
                                                    else forbid_encoder)),
             ("FILTER_OFF_QUERY", FilterOffQueryStep(settings)),
             ("CLUSTER_DOCUMENTS", ClusterDocumentsStep(settings, reducer)),
             ("MATCH_TOPICS", MatchTopicsStep(settings))]
    if options.analyze:
        steps.append(("ANALYZE_TOPICS", AnalyzeTopicsStep(settings, analyzer_factory)))
    started = time.perf_counter()
    counts = {}
    for name, step in steps:
        counts[name] = step(job_input, context).counts
    record = {"run_id": run_id, "name": options.name, "seed": seed, "version": version, "counts": counts,
              "seconds": round(time.perf_counter() - started, 1)}
    logger.info("lab run finished", extra={"run_id": run_id, "lab_name": options.name, "seed": seed, "seconds": record["seconds"]})
    return record


def build_documents(settings: Settings, base_run: str, version: str) -> dict[str, int]:
    """Build documents of one version, in the lab, for every item published in the window of a base run.

    The item set is taken from documents of any version published in `[T - cluster window, T]`, so a
    new version covers exactly the population the base run clustered.

    Args:
        settings: Settings whose MongoDB target is the lab database.
        base_run: Pipeline run whose evaluation time and cluster window define the items.
        version: Document version to build (see `compose.VERSION_OPTIONS`).

    Returns:
        Build counters (documents written, flags, removed hashtags, borrowed transcripts) and the item count.

    Raises:
        ValueError: The base run is missing or the version is unknown.
    """

    from datetime import timedelta

    from trend_processor.preprocessing.compose import options_for
    from trend_processor.steps.build_documents import build_partition, ocr_identity_key
    from trend_processor.storage.observations import channel_signatures

    options_for(version)
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        base = db[RUNS].find_one({"_id": base_run})
        if base is None or base.get("evaluated_at") is None or not base.get("parameters"):
            raise ValueError(f"base run {base_run} is missing from the lab copy; run `lab snapshot` first")
        end = base["evaluated_at"]
        start = end - timedelta(hours=int(base["parameters"]["cluster_window_hours"]))
        item_ids = sorted(db[DOCUMENTS].distinct("content_item_id", {"published_at": {"$gte": start, "$lte": end}}))
        signatures = channel_signatures(db[OBSERVATIONS], item_ids)
    started = time.perf_counter()
    counts = next(build_partition(item_ids, target=settings.mongo, version=version, run_id=f"lab-build-{uuid7()}",
                                  signatures=signatures, ocr_identity_key=ocr_identity_key(settings)))
    logger.info("lab documents built", extra={"counts": {"items": len(item_ids), **counts},
                                               "seconds": round(time.perf_counter() - started, 1)})
    return {"items": len(item_ids), **counts}


def transcript_observation_doc(latest: Mapping[str, object], transcript: Mapping[str, object], *, event_id: str,
                               line: int, imported_at: datetime) -> dict:
    """Build a synthetic observation carrying a backfilled transcript for one item.

    It copies the item's latest observation, is collected 1 ms earlier so it never becomes the
    latest one, and has no metrics. Document building then borrows its transcript like any older
    successful transcript. Kafka coordinates point to a fake topic so they never collide.

    Args:
        latest: Latest stored observation of the item.
        transcript: Successful transcript from the backfill file.
        event_id: Event ID of the backfill row (makes the synthetic ID deterministic).
        line: Line number in the backfill file.
        imported_at: Import time.

    Returns:
        Observation document.
    """

    from datetime import timedelta

    from trend_processor.preprocessing.selection import parse_utc

    synthetic_id = str(uuid5(TRANSCRIPT_NAMESPACE, event_id))
    collected = parse_utc(str(latest["collected_at"])) - timedelta(milliseconds=1)
    return {**latest, "_id": synthetic_id, "event_id": synthetic_id,
            "content": {**dict(latest["content"]), "transcript": dict(transcript)}, "metrics": None,
            "collected_at": collected.isoformat(timespec="microseconds").replace("+00:00", "Z"),
            "kafka": {"topic": TRANSCRIPT_TOPIC, "partition": 0, "offset": line},
            "ingest_run_id": "lab-import-transcripts", "stored_at": imported_at}


def import_transcripts(settings: Settings, path: Path) -> dict[str, int]:
    """Add backfilled transcripts to the lab as synthetic observations (lab only, never the pipeline database).

    Replaying the backfill file through Kafka would be ignored because its event IDs are already stored.

    Args:
        settings: Settings whose MongoDB target is the lab database.
        path: Raw-event JSON Lines with `content.transcript` (the transcript backfill output).

    Returns:
        Counters: file rows, successful transcripts, items found in the lab, inserted, already
        imported, skipped because the latest observation already has a transcript, items missing.
    """

    from pymongo.errors import BulkWriteError

    from trend_processor.preprocessing.identity import content_item_id
    from trend_processor.preprocessing.selection import latest_observation
    from trend_processor.steps.batching import chunked
    from trend_processor.storage.observations import observations_by_item

    counts = {"rows": 0, "transcripts": 0, "items_found": 0, "inserted": 0, "already_imported": 0,
              "latest_has_transcript": 0, "items_missing": 0}
    wanted: dict[str, tuple[int, str, dict]] = {}
    with path.open(encoding="utf-8") as handle:
        for line, raw in enumerate(handle, start=1):
            counts["rows"] += 1
            row = json.loads(raw)
            transcript = (row.get("content") or {}).get("transcript")
            if not transcript or transcript.get("status") != "SUCCESS" or not transcript.get("text"):
                continue
            counts["transcripts"] += 1
            # Several rows can describe one video; the last one wins, matching the latest observation.
            wanted[content_item_id(row["source"], row["external_id"])] = (line, row["event_id"], transcript)
    imported_at = datetime.now(timezone.utc)
    with connect(settings.mongo) as client:
        collection = client[settings.mongo.database][OBSERVATIONS]
        for chunk in chunked(sorted(wanted), COPY_BATCH):
            grouped = observations_by_item(collection, chunk)
            documents = []
            for item_id in chunk:
                history = [observation for observation in grouped.get(item_id, [])
                           if observation["kafka"]["topic"] != TRANSCRIPT_TOPIC]
                if not history:
                    counts["items_missing"] += 1
                    continue
                counts["items_found"] += 1
                latest = latest_observation(history)
                if ((latest.get("content") or {}).get("transcript") or {}).get("status") == "SUCCESS":
                    counts["latest_has_transcript"] += 1
                    continue
                line, event_id, transcript = wanted[item_id]
                documents.append(transcript_observation_doc(latest, transcript, event_id=event_id, line=line, imported_at=imported_at))
            if not documents:
                continue
            try:
                result = collection.insert_many(documents, ordered=False)
                counts["inserted"] += len(result.inserted_ids)
            except BulkWriteError as error:
                duplicates = sum(1 for failure in error.details.get("writeErrors", []) if failure.get("code") == 11000)
                if duplicates != len(error.details.get("writeErrors", [])):
                    raise
                counts["inserted"] += error.details.get("nInserted", 0)
                counts["already_imported"] += duplicates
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

    from trend_processor.processing.ocr import build_ocr, identity_of
    from trend_processor.steps.extract_ocr import extract_images, pending_images
    from trend_processor.storage.media import S3MediaReader
    from trend_processor.storage.observations import observations_by_item
    from trend_processor.storage.ocr import item_images
    from trend_processor.preprocessing.selection import latest_observation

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
