# deploy/

Everything that runs the TrendGi stack with Docker Compose, locally and on the deploy target (Coolify).

```
deploy/
├── compose.yaml            # app services: what runs, on deploy and locally (image + environment)
├── compose.override.yaml   # how to build those images (CI build overlay, local builds)
├── compose.dev.yaml        # local only: Kafka, MongoDB, MinIO, tools, profiles, host folders
├── compose.tiktok-ui.yaml  # optional desktop overlay: visible TikTok browser over X11
├── .env.example            # every ${VAR} the Compose files read; copy to .env
├── minio/Dockerfile        # local MinIO built from pinned upstream source
├── scripts/                # mongosh scripts that provision the server and processor MongoDB users
└── schedtest/compose.yaml  # disposable stack for end-to-end scraper schedule checks
```

## Configuration

Configuration is separated by purpose:

| What | Where | Versioned |
|---|---|---|
| Secrets and per-environment values (credentials, URIs, endpoints, ports) | `deploy/.env` locally, environment variables of the Coolify resource on deploy | No |
| Processing startup defaults | `x-processing-environment` in `compose.yaml` | Yes |
| Effective Processing configuration and per-run snapshots | Backend-managed MongoDB configuration, revisions and run records | Runtime data |

Each service in `compose.yaml` lists the variables it receives, so the file shows which service can
see which secret. Application tunables not listed there use their code defaults, documented in
`apps/<app>/.env.example` (reference only, never loaded). To change one on deploy, add it to the
service's `environment:` in `compose.yaml` so the change is reviewed and versioned.

## Local stack

```bash
cp deploy/.env.example deploy/.env   # then fill in the values
cd deploy
docker compose up -d --build
```

`COMPOSE_FILE` in `deploy/.env` layers `compose.yaml`, `compose.override.yaml` and `compose.dev.yaml`,
so commands run from `deploy/` need no `-f`, and `COMPOSE_PROFILES` makes a plain `up` start the whole
toolkit. Profiles: `admin-web` (server, bootstrap, admin web; `dashboard` is a compatibility alias), `user-web` (public site; `web` is an alias), `processor`, `scrapers` (scrapers and
MinIO), `tools` (kafbat-ui, mongo-express), `lab` (lab-mongo). Narrow one command with `--profile`
or `COMPOSE_PROFILES=admin-web docker compose up -d`.

| URL (127.0.0.1 only) | Service |
| --- | --- |
| http://localhost:3090 | Admin web (`DASHBOARD_PORT`) |
| http://localhost:4321 | Public web (`WEB_PORT`, when started) |
| http://localhost:8081 | kafbat-ui (Kafka) |
| http://localhost:9001 | MinIO console |
| http://localhost:8082 | mongo-express, read-only (`MONGO_EXPRESS_PORT`) |
The project name stays `deploy`, so existing volumes and the `deploy_backend` network are reused;
Compose also creates `deploy_infra`, where Kafka, MongoDB and MinIO answer as on the deploy target.

Scripts run from the repository root name the files explicitly; `deploy/.env` is still read because
the project directory is `deploy/`:

```bash
docker compose -f deploy/compose.yaml -f deploy/compose.override.yaml -f deploy/compose.dev.yaml --profile processor run --rm processor ...
```

### MongoDB users

The server and the processor each get their own MongoDB user. Run once against the local MongoDB and
append the output to `deploy/.env` (delete the empty `SERVER_MONGODB_URI=` / `PROCESSOR_MONGODB_URI=`
lines copied from the example first); never print it. The scripts refuse to replace an existing user:

```bash
umask 077
docker exec -i deploy-mongodb-1 mongosh --quiet --file /dev/stdin < deploy/scripts/provision-server.js >> deploy/.env
docker exec -i deploy-mongodb-1 mongosh --quiet --file /dev/stdin < deploy/scripts/provision-processor.js >> deploy/.env
```

## Deploy (Coolify)

Coolify runs `compose.yaml` only, from the git repository, with `TAG` moved to each release by CI
(`.github/workflows/pipeline.yml`, `deploy: coolify`). Enter the "Deploy" section of `.env.example`
as environment variables of the resource. Processing parameters are inside `compose.yaml` because
Coolify deploys that file alone: an `env_file` next to it is not copied to the server. The homeserver
sets `PROCESSING_COVERAGE_START` to its own first crawl window.

Kafka, MongoDB and MinIO are separate Coolify resources, shared with other projects. Each Coolify
resource gets its own network, so they meet the app on one extra network, `infra`:

| Resource | Joins `infra` as | Used by |
|---|---|---|
| MongoDB | `mongodb` | `SERVER_MONGODB_URI`, `PROCESSOR_MONGODB_URI` (as printed by the provision scripts) |
| Kafka | `kafka` (advertised listener `kafka:9092`) | `KAFKA_BOOTSTRAP_SERVERS` default |
| MinIO | `minio` | `MEDIA_S3_ENDPOINT` default |

Create it once on the server with `docker network create infra`, then add it to the compose file of
each infrastructure resource:

```yaml
services:
  kafka:            # mongodb / minio: the service of that resource
    networks:
      infra:
        aliases: [kafka]
networks:
  infra:
    external: true
```

Coolify's shared `coolify` network is not used for this: every resource registers its service names
there, so `server` or `dashboard` could resolve to another app's container. Locally,
`compose.dev.yaml` creates the network (`deploy_infra`) and joins the local containers under the same
names.

## Moving from the old env files (before 2026-11-21)

Copy each value into `deploy/.env` under its new name, check the stack starts, then delete the old file.

| Old file | Old variable | New variable in `deploy/.env` |
|---|---|---|
| `deploy/.env` | all | unchanged |
| `deploy/.env.server` | `SERVER_MONGODB_URI`, `SERVER_MONGODB_DATABASE` | unchanged |
| `deploy/.env.processor` | `PROCESSOR_MONGODB_URI`, `OPENAI_API_KEY`, `PROCESSOR_MEDIA_*` | unchanged |
| `deploy/.media.env` | `AWS_ACCESS_KEY_ID` | `MEDIA_S3_ACCESS_KEY_ID` |
| `deploy/.media.env` | `AWS_SECRET_ACCESS_KEY` | `MEDIA_S3_SECRET_ACCESS_KEY` |
| `deploy/.media.env` | `AWS_DEFAULT_REGION` | dropped (`MEDIA_S3_REGION` is used) |
| `deploy/.minio.env` | `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | unchanged |
| `apps/scraper/threads/.env` | `THREADS_USERNAME`, `THREADS_PASSWORD` | unchanged |
| `apps/scraper/youtube/.env` | `YOUTUBE_API_KEY` | unchanged |
| `~/.modal.toml` (mounted) | `token_id`, `token_secret` | `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` |
| `deploy/.env` | `MODAL_CONFIG` | dropped |
| `apps/*/.env` | other values | code defaults; a value you changed on purpose goes into `compose.yaml` |

To see which values in an old scraper `.env` differ from the defaults (prints names only):

```bash
diff <(grep -E '^[A-Z_]+=' apps/scraper/tiktok/.env | sort) <(grep -E '^[A-Z_]+=' apps/scraper/tiktok/.env.example | sort) | grep '^<' | cut -d= -f1
```
