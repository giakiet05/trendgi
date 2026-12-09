# TrendGi

**Discover and track trends across Vietnamese social content and online news.**

TrendGi (Trend Gì) is a self-hosted thesis project that collects content from Threads, TikTok, YouTube, Facebook and RSS publishers, groups related discussion into topics, and follows event trends over time. It includes an operator console and a separate public website.

A topic is not automatically a trend. TrendGi evaluates temporal activity, collection coverage and channel spread, while keeping supporting posts and the reasons behind each decision inspectable.

## What it does

- **Collect across five sources:** manage seeds, keywords, schedules and optional enrichment; inspect progress and pause, resume or cancel runs.
- **Build a traceable text pipeline:** preserve observations, derive versioned documents, reuse embeddings and apply configurable relevance and source-selection rules.
- **Discover and follow topics:** choose graph-based `valley_carve` or HDBSCAN clustering, continue topic identities across runs and inspect cluster maps.
- **Track event episodes:** compare activity with seasonal baselines, follow lifecycle states and renewed waves, and retain story/evidence history.
- **Analyze selected evidence:** optional OCR and structured LLM analysis enrich topics and trends; explicit user decisions remain distinct from model suggestions.
- **Operate and publish:** use the admin console for pipeline/backtests, access control and backup/restore; publish eligible results through the server-rendered public site.

## How it works

```mermaid
flowchart LR
    Sources[Threads / TikTok / YouTube / Facebook / News] --> Scrapers[Python scrapers]
    Scrapers --> Kafka[(Kafka)]
    Kafka --> Processor[Python / Spark Processor]
    Processor --> Mongo[(MongoDB)]
    Backend[Go Backend] -->|Commands and run tracking| Scrapers
    Backend -->|Step orchestration| Processor
    Backend --> Mongo
    Admin[React admin console] --> Backend
    Public[Astro public website] -->|Publication API| Backend
```

The Backend owns configuration, schedules and durable run history. Scrapers publish raw observations through Kafka; the Processor executes individual pipeline steps. Accepted observations stay separate from derived documents, run clusters, stable topics and trend episodes.

| Layer | Technologies |
| --- | --- |
| Backend and control plane | Go, Gin |
| Collection and processing | Python, FastAPI, Apache Spark |
| Semantic analysis | Embeddings, graph clustering / HDBSCAN, configurable OCR and LLM providers |
| Storage and transport | MongoDB, Kafka, S3-compatible media storage; optional Redis API cache |
| Web applications | React, TypeScript, Vite; Astro for the public site |
| Local deployment | Docker Compose |

## Try the admin demo

Docker is enough to explore the admin interface with synthetic data. From the repository root:

```bash
git clone https://github.com/giakiet05/trendgi.git
cd trendgi
docker build -f apps/admin-web/Dockerfile -t trendgi-admin-demo .
docker run --rm -p 127.0.0.1:3000:3000 \
  -e APP_DATA_MODE=demo trendgi-admin-demo
```

Open [localhost:3000](http://localhost:3000). Demo mode uses synthetic browser-local data; it does not collect posts or run the analytical pipeline. The container runs in the foreground and stops with Ctrl+C.

## Run the full system

The full pipeline needs Kafka, MongoDB and configured source access. Media enrichment uses S3-compatible storage; embedding, OCR and LLM execution depend on the selected providers. OCR and narrative analysis are optional, and source availability varies.

Start with [the deployment guide](deploy/README.md), which covers the Compose layers, profiles, database-user provisioning and local configuration. Use [deploy/.env.example](deploy/.env.example) for variable names; real credentials belong in your private deployment environment. The admin console and public site are separate services, `admin-web` and `user-web`.

Backend access control supports OIDC sessions and configured service credentials. The explicit development authentication mode is restricted to development deployments.

## Documentation

| Guide | Contents |
| --- | --- |
| [Documentation index](docs/README.md) | Reading order and current versus historical material |
| [Architecture](docs/03-architecture.md) | Components, ownership, interfaces and code map |
| [Collection](docs/scraping.md) and [sources](docs/sources.md) | Crawl flow, source capabilities and run control |
| [Pipeline walkthrough](docs/pipeline-walkthrough.md) | From raw observations to topics and trends |
| [Trend model](docs/trend.md) and [data rules](docs/trend-processing.md) | Detection, lifecycle, identity, retention and recovery |
| [API reference](docs/04-api.md) and [persistence](docs/05-database.md) | Current boundaries and implementation definitions |
| [Backup and restore](docs/backup-runbook.md) | Backup setup, restore semantics and isolated drills |
| [Architecture decisions](docs/adr/README.md) | Design rationale and historical decisions |

## Repository layout

```text
apps/
  server/       Go Backend and backup worker
  processor/    Python/Spark pipeline worker
  scraper/      Five source adapters and shared control/publication code
  admin-web/    React operator console
  user-web/     Astro public website
packages/       Shared contracts, UI assets and GPU deployment scripts
deploy/         Compose configuration and operational tooling
experiments/    Research, labels, evaluation tools and retained results
docs/           Implementation guides, requirements and decisions
```

Academic reports and working plans are retained locally under the gitignored `docs/report/` and `docs/plans/` directories. They are not required to read the public guides or run the code.

## Testing and research scope

Component checks run in Docker; see the owning component's README and Makefile for commands. Quality evaluation is separate: [ground-truth tools](experiments/ground-truth/README.md), [trend-detection experiments](experiments/trend-detection/README.md) and [analysis judging](experiments/analysis-judge/README.md) report results for declared datasets and configurations.

This is a research project with changing algorithms and source adapters. Performance targets and historical experiment results are not guarantees for another deployment. Retrospective backtests can include posts collected after their publication time; they do not establish real-time discovery latency. Review evidence, corpus coverage and run parameters when interpreting a trend.
