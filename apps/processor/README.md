# Processor

Batch preprocessing pipeline: reads raw events from Kafka with Spark, stores them in MongoDB and builds versioned analysis documents. Design and decisions: [processor-structure.md](../../docs/processor-structure.md).

## Steps

| Step | Engine | Output |
| --- | --- | --- |
| `SEAL_INPUT` | Kafka watermarks | Half-open offset ranges (or reprocess criteria) frozen on `processing_runs` |
| `INGEST` | Spark batch read of the sealed ranges | `item_observations` (raw event unchanged + 5 fields), recomputed `content_items` |
| `BUILD_DOCUMENTS` | Spark over item IDs | `item_documents` for `PREPROCESSING_VERSION` |

`REPROCESS` runs skip `INGEST` and rebuild documents of items last seen in a time window from MongoDB.

## Layout

```text
src/trend_processor/
├── __main__.py        CLI adapter (ingest / reprocess / retry / preprocess-jsonl / replay-jsonl)
├── jsonl.py           file mode: same rules in plain single-threaded Python
├── replay.py          publish a JSONL export into an isolated Kafka
├── app.py             composition root
├── config.py          settings from environment
├── logs.py            JSON logging
├── spark.py           SparkSession factory
├── execution/         run lifecycle, step attempts, single-run lock, Protocols
├── steps/             SEAL_INPUT, INGEST, BUILD_DOCUMENTS handlers (Spark orchestration)
├── preprocessing/     pure-Python rules: record parsing, normalization, composition, selection
└── storage/           MongoDB repositories, indexes, Kafka watermarks
```

`preprocessing/` imports neither Spark nor MongoDB, so the same rules run inside Spark executors or in plain Python for benchmarks.

## Configuration

| Variable | Required | Default | Meaning |
| --- | --- | --- | --- |
| `PROCESSOR_MONGODB_URI` | yes | | MongoDB connection string |
| `PROCESSOR_MONGODB_DATABASE` | no | `trend_detection` | Database name |
| `KAFKA_BOOTSTRAP_SERVERS` | yes | | Kafka bootstrap list |
| `PROCESSOR_RAW_TOPICS` | no | four `raw-*` topics | Comma-separated topics to ingest |
| `SPARK_MASTER` | no | `local[*]` | Spark master URL |
| `PROCESSOR_WRITE_BATCH_SIZE` | no | `500` | Bulk write / lookup batch size |
| `PROCESSOR_SPARK_CONF` | no | empty | Extra Spark properties, `;`-separated, e.g. `spark.driver.memory=4g; spark.executor.memory=2g; spark.executor.cores=2` |
| `PROCESSOR_MONGODB_TIMEOUT_MS` | no | `10000` | MongoDB server selection timeout (driver and executors) |
| `PROCESSOR_KAFKA_TIMEOUT_SECONDS` | no | `10` | Kafka metadata/watermark timeout |
| `PROCESSOR_LOG_LEVEL` | no | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `PROCESSOR_SPARK_JARS_DIR` | image sets it | `/opt/spark-jars` | Kafka connector JARs baked at build time |
| `PROCESSOR_ALLOW_REPLAY` | no | unset | `1` enables `replay-jsonl`; set only on isolated brokers |

For a Spark cluster, every worker must run this same image (same Python and `trend_processor` package) and reach MongoDB and Kafka.

Preprocessing rules (`PREPROCESSING_VERSION`, short-text threshold, HTML parts) are deliberately code, not environment: changing them must bump the version so stored documents stay traceable.

Dependencies are locked in `uv.lock`; the image installs exactly those hash-checked versions. After changing `pyproject.toml`, run `uv lock` in `apps/processor` and commit the lockfile.

## Shutdown

SIGTERM/SIGINT during a run marks the running attempt `FAILED` with `ProcessInterrupted`, releases the run lock, stops Spark and exits with `128 + signal` (143 for SIGTERM). Resume with `retry <run_id>`. Signals arriving while the Spark JVM starts are handled right after startup, because interrupting PySpark's gateway launch would orphan the JVM. SIGKILL cannot be handled: a killed run keeps its lock until released manually (an automatic stale-lock policy is still an open design decision).

## Run

```bash
docker build -f apps/processor/Dockerfile -t thesis-processor .
```

```bash
docker run --rm --network <backend-network> -e PROCESSOR_MONGODB_URI -e KAFKA_BOOTSTRAP_SERVERS=kafka:9092 thesis-processor ingest
```

Other commands: `reprocess --from 2026-11-01T00:00:00Z --until 2026-11-11T00:00:00Z [--source news]`, `retry <run_id>`. Exit codes: 0 success, 1 run failed (recorded on the run), 2 invalid input or configuration, 3 another run active, 128 + signal when interrupted.

CLI commands are thin adapters over `ExecutionService`, `preprocess_jsonl` and `replay_jsonl`; a future HTTP/UI adapter should call the same functions.

## Running on a JSONL dataset

Two ways, both on the same rules:

- `preprocess-jsonl`: plain Python, no Spark/Kafka/MongoDB. Writes `items.jsonl`, `documents.jsonl` and `report.json` (counts, first 1,000 rejections with line numbers, input SHA-256, stage timings) into a new directory; never overwrites. Also the single-thread baseline for benchmarks.
- `replay-jsonl` then `ingest`: publishes each line unchanged to its source topic of an isolated broker (keys `source:external_id`, like the scrapers), then runs the real Spark pipeline. Replay refuses to run unless `PROCESSOR_ALLOW_REPLAY=1`, which only the dataset stack sets.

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
docker compose -f apps/processor/docker-compose.dataset.yml run --rm processor ingest
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml run --rm processor preprocess-jsonl /data/kafka-dataset-20261104T133331Z/raw-posts.jsonl --output /output/ground-truth-v1
```

```bash
docker compose -f apps/processor/docker-compose.dataset.yml down
```

## Tests

Unit and integration suites run in Docker against an isolated Kafka and MongoDB (no volumes):

```bash
docker compose -f apps/processor/docker-compose.test.yml run --rm --build processor-test
```

```bash
docker compose -f apps/processor/docker-compose.test.yml down
```

Always run `down` afterwards: the integration test asserts exact offsets and needs a fresh broker.

Verified on 2026-11-11: 41 unit tests and 4 integration tests pass. Integration covers ingest with replay and all rejection codes, empty run, incremental run, lock conflict, reprocess, CLI, a replay parity check that Spark and file mode build identical documents, `PROCESSOR_SPARK_CONF` reaching the session, and SIGTERM during INGEST followed by a successful `retry`.

On the 66,817-event ground-truth export (16-thread machine, `local[*]`): every event was accepted; Spark ingest took about 36 s including MongoDB writes (INGEST 28 s, BUILD_DOCUMENTS 8 s) and `preprocess-jsonl` about 27 s writing files. All 65,985 documents were identical between the two paths. These are single smoke measurements, not a benchmark: the two paths write to different sinks.
