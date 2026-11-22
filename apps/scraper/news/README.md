# News scraper

The News scraper collects configured official RSS sources, maps each article directly to `RawPostEvent`, publishes acknowledged records to `raw-news`, and emits one final `SourceHealthEvent` to `source-health`.

CLI publisher seeds are data in `seeds.json`; the API receives complete publisher definitions from the backend without reading that file. Runtime and deployment defaults come from environment variables documented in `.env.example`. Discovery, bounded HTTP fetch, timestamp handling and canonical URLs reuse the rules proven in `apps/experiments/news/news_experiment.py`.

## Feed publication

Each completed feed is published immediately on the collection owner thread, even while other feed requests in the current bounded worker wave are still running. A run-local canonical URL set deduplicates articles across feeds and publishers. The first completed discovery wins; later feeds do not amend the already published event's metadata. Each new run starts with a fresh set. Raw event schemas are unchanged.

Normal API execution retains the current worker wave's content and the run's URL set, rather than all article payloads. Confirmed counts advance after every feed batch. A Kafka failure stops the run with `PUBLISH_FAILED`, retains prior and partial delivery acknowledgments, and never retries an ambiguous batch. Source health is published only at normal completion.

Pause/cancel stops scheduling new waves, drains current feed requests and publishes their completed results before acknowledging the stop. Resume preserves deduplication and counters. A cancelled run does not republish delivered feeds or invent a `DOWN` health event. Process crashes may still lose unacknowledged work; no restart recovery or durable local queue is provided.

## Private control API

The control API is organized under `src/news_scraper/api/`:

- `app.py` creates the FastAPI application and manages startup/shutdown dependencies.
- `routes.py` exposes the four HTTP endpoints and maps command errors to HTTP responses.
- `schemas.py` defines request validation, response models, and poll states.
- `worker.py` owns the queue, idempotency indexes, and in-memory poll history.

The ASGI entrypoint is `news_scraper.api.app:app`.

The production container runs a private FastAPI service on port `8000`. The Go backend owns scheduling and uses only these endpoints:

```text
POST /internal/polls
GET  /internal/polls/{poll_id}
GET  /healthz
GET  /readyz
```

`POST /internal/polls` accepts a UUIDv7 `command_id` and a required nonempty `targets` array of complete publisher definitions:

```json
{"command_id":"01900000-0000-7000-8000-000000000001","targets":[{"kind":"SEED","target_key":"example","display_name":"Example","channel_config":{"publisher_id":"example.com","feed_urls":["https://example.com/rss"]}}],"options":{"request_timeout_seconds":20,"worker_count":8,"item_limit_per_feed":100}}
```

News rejects keyword targets. Omitted options use environment defaults; an omitted item limit preserves `NEWS_LIMIT_PER_FEED=0` as unlimited, while explicit limits must be positive. Overrides affect only that poll. A new command returns `202 Accepted`; an identical effective replay returns the existing poll with `200 OK`; changed targets/options for the same ID return `409 COMMAND_ID_REUSED`. The backend polls status while raw records flow only through Kafka.

Start the API with Kafka and initialized topics:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers up -d --build news-scraper
```

## Unit tests

Run from the repository root:

```bash
docker build -f apps/scraper/news/Dockerfile -t thesis-news-scraper:test .
docker run --rm \
  --entrypoint python \
  -v "$PWD/apps/scraper/news/tests:/workspace/apps/scraper/news/tests:ro" \
  -w /workspace/apps/scraper/news \
  thesis-news-scraper:test \
  -m unittest discover -s tests -v
```

## Bounded live CLI poll

Start Kafka, initialize topics, and run one direct-feed publisher with a JSONL mirror:

```bash
mkdir -p apps/scraper/news/tmp
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml up -d kafka
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml run --rm kafka-init
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile scrapers run --rm \
  --entrypoint python news-scraper -m news_scraper \
  --publisher tienphong \
  --limit-per-feed 5 \
  --output-dir /app/tmp
```

Each poll creates:

```text
tmp/<poll_id>/raw-news.jsonl
tmp/<poll_id>/source-health.jsonl
```

The raw mirror appends after each fully acknowledged feed batch; a failed partial batch is not mirrored. The `tmp/` tree is diagnostic evidence only and is ignored by Git and Docker builds. Kafka remains the production output.

## Kafka UI

Start the optional local tool profile:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile tools up -d kafbat-ui
```

Open `http://localhost:8081`, select the `local` cluster, then inspect `Topics` → `raw-news` → `Messages` or `Topics` → `source-health` → `Messages`.

### Runtime defaults

`GET /internal/runtime-config` exposes only allowlisted numeric startup defaults to the Backend. It does not expose credentials, broker settings, or paths and does not change active runs. The public proxy and no-op update rules are defined in `docs/04-api.md`. Existing containers must be rebuilt to expose this route.
