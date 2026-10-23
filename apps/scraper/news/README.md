# News scraper

The News scraper collects configured official RSS sources, maps each article directly to `RawPostEvent`, publishes acknowledged records to `raw-news`, and emits one final `SourceHealthEvent` to `source-health`.

Publisher seeds are data in `seeds.json`. Runtime and deployment settings come from environment variables documented in `.env.example`. The implementation reuses the discovery, bounded HTTP fetch, timestamp handling, canonical URL, and cross-feed deduplication rules proven in `apps/experiments/news/news_experiment.py`.

## Unit tests

Run from the repository root:

```bash
docker build -f apps/scraper/news/Dockerfile -t thesis-news-scraper:test .
docker run --rm \
  --entrypoint python \
  -v "$PWD/apps/scraper/news/tests:/workspace/apps/scraper/news/tests:ro" \
  -w /workspace/apps/scraper/news \
  thesis-news-scraper:test \
  python -m unittest discover -s tests -v
```

## Bounded live poll

Start Kafka, initialize topics, and run one direct-feed publisher with a JSONL mirror:

```bash
mkdir -p apps/scraper/news/tmp
docker compose -f deploy/docker-compose.yml up -d kafka
docker compose -f deploy/docker-compose.yml run --rm kafka-init
docker compose -f deploy/docker-compose.yml --profile scrapers run --rm news-scraper \
  --publisher tienphong \
  --limit-per-feed 5 \
  --output-dir /app/tmp
```

Each poll creates:

```text
tmp/<poll_id>/raw-news.jsonl
tmp/<poll_id>/source-health.jsonl
```

The `tmp/` tree is diagnostic evidence only and is ignored by Git and Docker builds. Kafka remains the production output.

## Kafka UI

Start the optional local tool profile:

```bash
docker compose -f deploy/docker-compose.yml --profile tools up -d kafbat-ui
```

Open `http://localhost:8081`, select the `local` cluster, then inspect `Topics` → `raw-news` → `Messages` or `Topics` → `source-health` → `Messages`.
