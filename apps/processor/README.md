# Processor

Pipeline worker. The Go Backend owns pipeline runs and dispatches one **job** (one attempt of one step) at a time over a private HTTP API; this process executes it with Spark and writes MongoDB. Design and decisions: [processor-structure.md](../../docs/03-architecture.md), [ADR-0011](../../docs/adr/0011-backend-orchestrated-pipeline.md), [ADR-0012](../../docs/adr/0012-processing-bertopic-without-bertrend.md) (Processing).

Current execution and algorithm details are in [the pipeline guide](../../docs/pipeline-walkthrough.md). Dated verification sections below retain their original test counts and scope; they are not new validation of the current release.

## Steps

| Step | Engine | Input (from the Backend) | Output |
| --- | --- | --- | --- |
| `SEAL_INPUT` | Kafka watermarks | `previous_offsets` (INGEST), `criteria` (REPROCESS) or `evaluated_at` (EVALUATE) | Sealed half-open offsets or window, always with the evaluation time `evaluated_at` (T) |
| `STORE_OBSERVATIONS` | Spark batch read of the sealed ranges | `offsets` | `item_observations` (raw event unchanged + 5 fields), recomputed `content_items` |
| `EXTRACT_OCR` | Modal GPU app `trend-ocr` (Paddle detection + VietOCR) on images read from MinIO | `offsets` or `criteria` | `media_ocr` (one result per image hash and engine); skipped without `OCR_PROVIDER` |
| `BUILD_DOCUMENTS` | Spark over item IDs | `offsets` or `criteria` | `item_documents` for `PREPROCESSING_VERSION` |
| `SELECT_DOCUMENTS` | MongoDB query | `evaluated_at`, `parameters` | `run_documents`: documents of `[T − cluster window, T]` of the current version without excluding flags, frozen for the run |
| `EMBED_DOCUMENTS` | Modal GPU encoder (or local) | `evaluated_at`, `parameters` | `document_embeddings` for selected documents without a vector of this encoder; `query_embeddings` when the query gate is on |
| `FILTER_OFF_QUERY` | Centered cosine to the keyword query | `evaluated_at`, `parameters` | `run_documents.query_relevance` / `excluded_reason: off_query`, `content_items.topic_membership` of excluded items |
| `CLUSTER_DOCUMENTS` | Configured valley_carve or HDBSCAN strategy, shared descriptions and optional map | `evaluated_at`, `parameters` | `run_clusters` (keywords, centroid, representative and sampled members), `run_documents.cluster_label` |
| `MATCH_TOPICS` | Configured shared-item or centroid matching with continuation guards | `evaluated_at`, `parameters` | `topics` (stable IDs), `topic_assignments`, `content_items.topic_membership` |
| `ANALYZE_TOPICS` | OpenAI Decisions API (coherence, scope with probabilities) + Responses API with Structured Outputs (Vietnamese name, summary) | `evaluated_at`, `parameters` | `topics.analysis` for new or changed topics of the run; skipped without `LLM_PROVIDER` (`OPENAI_API_KEY` is read by the SDK) |
| `EVALUATE_TRENDS` | Temporal detection, evidence and lifecycle | `evaluated_at`, `parameters` | `topic_observations` (with BERTrend-style baseline label), `trends`, `trend_observations` |
| `ANALYZE_TRENDS` | Configured structured episode/story analysis | `evaluated_at`, `parameters` | `trend_analyses`, current trend analysis |

## Private job API

| Endpoint | Behaviour |
| --- | --- |
| `POST /internal/jobs` | Closed body `{job_id (UUIDv7), run_id, step, attempt_number, input}`. `202` new, `200` identical replay, `409 COMMAND_CONFLICT` (same ID, other payload), `409 WORKER_BUSY` (another job active), `503 WORKER_NOT_READY` |
| `GET /internal/jobs/{job_id}` | Snapshot `{state, progress, result {counts, output, preprocessing_version}, error, snapshot_revision, control_revision, ...}`; `404 JOB_NOT_FOUND` after a restart |
| `PUT /internal/jobs/{job_id}/control` | `{action: "cancel", control_revision}`; `409 CONTROL_CONFLICT` for stale revisions or finished jobs. Pause/resume live in the Backend |
| `GET /internal/watermarks` | Low/high watermark of every raw-topic partition; the Backend computes the ingest backlog from it. `503 KAFKA_UNAVAILABLE` when Kafka cannot be read |
| `GET /healthz`, `GET /readyz` | Liveness; readiness checks the worker thread, MongoDB and Kafka and reports `preprocessing_version` |

Job states: `QUEUED`, `RUNNING`, `CANCEL_REQUESTED`, `CANCELLED`, `COMPLETED`, `FAILED` (codes `STEP_FAILED`, `INTERRUPTED`, `EMBEDDING_NOT_CONFIGURED`, `EMBEDDINGS_MISSING`). Jobs live in memory only; the Backend turns a lost job into `UNKNOWN` and the user retries, which is safe because every write is idempotent.

## Layout

```text
src/trend_processor/
├── __main__.py        CLI: serve / preprocess-jsonl / replay-jsonl
├── app.py             composition root (handlers, Spark provider, job manager)
├── config.py          settings from environment
├── logs.py            JSON logging
├── spark.py           SparkProvider: shared session, per-job cancellable groups, idle stop
├── offsets.py         OffsetRange and the watermark source protocol
├── worker/            private job API (FastAPI), JobManager, closed schemas
├── steps/             preprocessing and Processing step handlers
├── preprocessing/     pure-Python rules: record parsing, normalization, composition, selection
├── storage/           MongoDB repositories, indexes, Kafka watermarks
├── jsonl.py           file mode: same rules in plain single-threaded Python
└── replay.py          publish a JSONL export into an isolated Kafka
```

`preprocessing/` imports neither Spark nor MongoDB, so the same rules run inside Spark executors or in plain Python for benchmarks.

## Configuration

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `PROCESSOR_MONGODB_URI` | yes | | MongoDB connection string |
| `PROCESSOR_MONGODB_DATABASE` | no | `trend_detection` | Database name |
| `KAFKA_BOOTSTRAP_SERVERS` | yes | | Kafka bootstrap list |
| `PROCESSOR_RAW_TOPICS` | no | every `raw-*` topic in `trend_contracts` (five) | Comma-separated topics to ingest |
| `SPARK_MASTER` | no | `local[*]` | Spark master URL |
| `PROCESSOR_WRITE_BATCH_SIZE` | no | `500` | Bulk write / lookup batch size |
| `PROCESSOR_SPARK_CONF` | no | empty | Extra Spark properties, `;`-separated, e.g. `spark.driver.memory=4g; spark.executor.memory=2g; spark.executor.cores=2` |
| `PROCESSOR_MONGODB_TIMEOUT_MS` | no | `10000` | MongoDB server selection timeout (driver and executors) |
| `PROCESSOR_KAFKA_TIMEOUT_SECONDS` | no | `10` | Kafka metadata/watermark timeout |
| `PROCESSOR_LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `PROCESSOR_SPARK_JARS_DIR` | image sets it | `/opt/spark-jars` | Kafka connector JARs baked at build time |
| `PROCESSOR_HTTP_PORT` | no | `8000` | Port of the private job API |
| `PROCESSOR_SPARK_IDLE_SECONDS` | no | `300` | Stop the shared Spark session after this long without a job |
| `PROCESSOR_ALLOW_REPLAY` | no | unset | `1` enables `replay-jsonl`; set only on isolated brokers |

For a Spark cluster, every worker must run this same image (same Python and `trend_processor` package) and reach MongoDB and Kafka.

Preprocessing rules (`PREPROCESSING_VERSION`, short-text threshold, HTML parts, junk rules in `preprocessing/cleaning.py`) are deliberately code, not environment: changing them must bump the version so stored documents stay traceable. Since v2, generic and channel-signature hashtags are removed from `analysis_text`, and bot, reply and low-content documents are flagged (`flags.bot_author`, `flags.reply`, `flags.low_content`); flagged documents stay stored but Processing skips them. BUILD_DOCUMENTS reports a counter for each flag.

Dependencies are locked in `uv.lock`; the image installs exactly those hash-checked versions. After changing `pyproject.toml`, run `uv lock` in `apps/processor` and commit the lockfile.

## Shutdown

Uvicorn turns SIGTERM/SIGINT into a graceful shutdown: the running job is stopped (its Spark job group is cancelled) and reported `FAILED / INTERRUPTED`, Spark is stopped, and the process exits with the signal's status (143 in Docker). The Backend then sees the job as lost and the run as `UNKNOWN`; retry it from the dashboard. SIGKILL is handled the same way from the Backend's point of view (`JOB_LOST`). Give the container a stop grace period (the deploy compose uses 90 s).

## Run

The worker runs in the deploy stack next to the server (`deploy/compose.yaml`, profile `processor`; the server reaches it at `PROCESSOR_URL=http://processor:8000`). Pipeline runs are created, paused, resumed, cancelled and retried through the Backend API or the dashboard's Pipeline tab, never from this CLI.

Provision the worker's MongoDB user once (`readWrite` on `trend_detection` only). The URI is appended to the private, gitignored `deploy/.env`; never print it:

```bash
umask 077; docker exec -i deploy-mongodb-1 mongosh --quiet --file /dev/stdin < deploy/scripts/provision-processor.js >> deploy/.env
```

Processing parameters and the encoder are versioned in `x-processing-environment` of `deploy/compose.yaml`, merged into the server and the worker. Modal credentials are `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` in `deploy/.env` (the pair from `~/.modal.toml`); the OpenAI key is `OPENAI_API_KEY` there too.

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile dashboard --profile processor up -d --build server-bootstrap server admin-web processor
```

Local raw Kafka retention defaults to 14 days (`KAFKA_RAW_RETENTION_MS`); remote broker configuration can differ. Accepted raw observations are also persisted in MongoDB. A database without pipeline runs ingests from the first retained offset; expired broker data cannot be replayed. See [data rules](../../docs/trend-processing.md).


```bash
docker build -f apps/processor/Dockerfile -t thesis-processor .
```

```bash
docker run --rm --network <backend-network> --network-alias processor -e PROCESSOR_MONGODB_URI -e KAFKA_BOOTSTRAP_SERVERS=kafka:9092 thesis-processor serve
```

CLI exit codes for the file commands: 0 success, 1 failure, 2 invalid input or configuration.

## Running on a JSONL dataset

Optional and isolated from the deploy stack, which is the main stack; it is not left running.

Two ways, both on the same rules:

- `preprocess-jsonl`: plain Python, no Spark/Kafka/MongoDB. Writes `items.jsonl`, `documents.jsonl` and `report.json` (counts, first 1,000 rejections with line numbers, input SHA-256, stage timings) into a new directory; never overwrites. Also the single-thread baseline for benchmarks.
- `replay-jsonl` then a pipeline run: publishes each line unchanged to its source topic of an isolated broker (keys `source:external_id`, like the scrapers); then start an ingest run from the dataset stack's dashboard (profile `stack`, http://127.0.0.1:3100/admin/pipeline). Replay refuses to run unless `PROCESSOR_ALLOW_REPLAY=1`, which only the dataset stack sets.

`docker-compose.dataset.yml` provides that isolated Kafka and MongoDB (MongoDB published on `127.0.0.1:27018` for inspection, no volumes). `DATASET_DIR` (default `experiments/bertopic/data`) is mounted read-only at `/data`, `OUTPUT_DIR` (default `experiments/preprocessing/output`, git-ignored; create it first) at `/output`.

```bash
mkdir -p experiments/preprocessing/output
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml up -d --build --wait kafka mongodb
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml run --rm processor replay-jsonl /data/kafka-dataset-20261104T133331Z/raw-posts.jsonl
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml --profile stack up -d --build --wait worker server dashboard
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml run --rm processor preprocess-jsonl /data/kafka-dataset-20261104T133331Z/raw-posts.jsonl --output /output/ground-truth-v1
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml down
```

## Processing and backtests

Processing parameters come from the Backend (`PROCESSING_*`, snapshotted per run); the worker only needs an encoder. `EMBEDDING_PROVIDER=modal` calls the deployed app `trend-embed` (`packages/modal-apps/embed.py`) with the model of the run's embedding profile (`packages/contracts/src/trend_contracts/embedding_profiles.json`, selected by `embedding_profile` in the processing configuration; the default is `e5-large`, `intfloat/multilingual-e5-large-instruct` at a pinned revision); credentials come from `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET` or a mounted `~/.modal.toml` (the deploy and dataset stacks mount it read-only). The image excludes torch: BERTopic only imports sentence-transformers lazily, so `pyproject.toml` overrides it away; `EMBEDDING_PROVIDER=local` requires installing `sentence-transformers` separately.

`deploy/compose.yaml` enables Processing with trial parameters and `PROCESSING_COVERAGE_START` defaulting to `2026-10-20T00:00:00Z` (the first local crawl on 2026-11-03 backfilled posts from then; earlier windows count as unobserved); each environment can set its own. Evaluate one time from the dashboard (**Evaluate at…**) or a series with the backtest command, which creates EVALUATE runs through the Backend in ascending order and writes `runs.csv`, `topic_observations.csv` (status vs. BERTrend-style label) and `trend_observations.csv` (not yet run against the deploy stack):

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor run --rm -v "$PWD/experiments/backtest:/output" processor backtest --server http://server:8080 --from 2026-10-25T00:00:00+00:00 --to 2026-11-04T12:00:00+00:00 --step-hours 6 --output /output/backtest-v1
```

Evaluation times must not go backwards within one topic namespace (`409 PIPELINE_EVALUATION_OUT_OF_ORDER`). Dashboard backtest series use their own namespaces, so a new series can repeat the same time window without changing live results.

Dashboard backtest series freeze the complete Processing parameter snapshot when created. Each run reuses it, including after pause or server restart; later live configuration changes do not affect the series. The form supports the same parameter overrides as a manual run.

| Parameter | Values | Behaviour |
| --- | --- | --- |
| `analysis_mode` | `none`, `topics_only`, `full` | `none` skips both LLM steps and ignores stored LLM topic judgements during detection; `topics_only` analyzes topics and computes trends without trend briefings; `full` keeps both analysis steps. Omitted values preserve `full`; new dashboard series default to `none`. |
| `data_sources` | Nonempty list of `threads`, `tiktok`, `youtube`, `news`, `facebook`; omitted means all | Filters the document population before embedding and clustering. |
| `discovery_scope` | `all`, `seed_only` | `seed_only` keeps items with seed discovery evidence in the stored corpus, including items also discovered through keyword expansion. Missing provenance does not count as seed. |

Source and discovery filters apply to both stored text and recomposed recipes. Detection uses the selected population for its totals and source coverage. `none` disables LLM coherence/scope filtering, so its detected trends can differ from `full`; explicit user controls still apply. Skipping LLM analysis does not disable embedding calls when vectors are missing. Warm-up and cached-only execution are not part of these options.

This is a parameter snapshot, not a copy of the input corpus or worker environment. Backtests keep the existing retrospective `published_at` semantics, including backfilled posts collected after the evaluation time; source and seed filtering do not create a causal replay. Compare series against the same dataset and deployed code version when measuring algorithm changes.

The deploy stack was first filled on 2026-11-14: one INGEST without Processing (67,700 observations, 66,711 items and `v2` documents from the first retained offsets), then one EVALUATE at `2026-11-05T00:00:00Z`, the time of the ground-truth reference run.

## Backfilled transcripts

Items scraped before 2026-11-07 have no transcript; the backfill in `experiments/transcripts/output`
has about 12,200 of them. `import-transcripts` adds each one to `item_observations` of the pipeline
database as a synthetic observation (copy of the item's latest observation, the transcript, no
metrics, Kafka topic `backfill-transcripts`), so the next BUILD_DOCUMENTS of the item includes it.
It writes nothing else, refuses to run unless `--confirm-database` equals `PROCESSOR_MONGODB_DATABASE`,
and inserts nothing on a second run. Run it with `--dry-run` first, then without, then a REPROCESS:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor run --rm --no-deps \
  -v "$PWD/experiments/transcripts/output:/transcripts:ro" processor import-transcripts \
  --file /transcripts/dataset-with-transcripts-tiktok-headless-20261109/raw-posts.jsonl --confirm-database trend_detection --dry-run
```

To undo: `db.item_observations.deleteMany({"kafka.topic": "backfill-transcripts"})`, then REPROCESS.

## Tests

Unit and integration suites run in Docker against an isolated Kafka and MongoDB (no volumes):

```bash
docker compose -f apps/processor/docker-compose.test.yml run --rm --build processor-test
```

```bash
docker compose -f apps/processor/docker-compose.test.yml down
```

Always run `down` afterwards: the integration tests assert exact offsets and need a fresh broker.

Verified on 2026-11-12: 47 unit tests (job manager, schemas, API status codes, Spark provider, rules) and 5 integration tests that drive the real worker over HTTP: ingest with replay and all rejection codes, empty and incremental runs, `WORKER_BUSY`, identical resubmission, reprocess, Spark/file-mode parity, cancellation during INGEST followed by a consistent re-run, and SIGTERM during INGEST without an orphaned JVM.

End to end on the 66,817-event ground-truth export (dataset stack: worker + server + dashboard): pausing right after creation stopped after SEAL_INPUT with no further job; resume then cancel during INGEST ended `CANCELLED`; killing the worker during INGEST produced `UNKNOWN / JOB_LOST`, and retry completed (INGEST attempt 2 replayed all 66,817 records without duplicates, 65,985 documents identical to `preprocess-jsonl`). One full ingest of this dataset takes about 36 s with `local[*]` on a 16-thread machine (single measurement, not a benchmark).
