# Server

The Go server implements the scraper config, seed-channel, and keyword APIs in one modular
monolith. Run dispatch, scheduling, tracking, and admin
authentication are pending.

## Local configuration

Copy the names from `.env.example` into the process environment. The Go binary
does not load `.env` files directly.

## Docker verification

```sh
docker build --target test -t thesis-server-test .
docker build -t thesis-server .
```

The model and service packages can be checked independently of HTTP/MongoDB.
From this directory, after building the test image:

```sh
docker run --rm --network none thesis-server-test \
  sh -c 'go test -count=1 ./internal/scraper/model ./internal/scraper/service && go vet ./internal/scraper/model ./internal/scraper/service'
```

For all integration tests, use a disposable MongoDB instance and pass
`MONGODB_TEST_URI` into the Go test container. Each test creates and drops its own
database. From this directory, after building `thesis-server-test`:

```sh
docker run --rm -d --name thesis-server-mongo-test mongo:7.0
docker run --rm --network container:thesis-server-mongo-test \
  -e MONGODB_TEST_URI=mongodb://127.0.0.1:27017 \
  thesis-server-test go test -count=1 -cover ./...
docker stop thesis-server-mongo-test
```

The repository tests cover BSON mapping, missing configs, stale revisions,
atomic revision increments, clearing runtime overrides, concurrent optimistic
updates, and database-unavailable classification.

Verified on 2026-10-31 with Go 1.27 and MongoDB 7 in Docker: all package tests
passed, all four MongoDB repository integration tests passed, `go vet ./...`
passed, and the production image built successfully. The integration tests use
an isolated database per case and include two concurrent writers competing on
the same expected revision. A production-image smoke test also returned `200`
from `/healthz` and `503` from `/readyz` while MongoDB was intentionally
unavailable.

## Seed channels

The implemented routes are GET/POST `/api/v1/scrapers/:source/seed-channels`
and PUT `/api/v1/scrapers/:source/seed-channels/:seed_channel_id`. Requests and
responses follow `docs/04-api.md`. List queries support active filtering,
pagination, and stable sorting. PUT preserves ID, source, and creation time;
`is_active=false` disables a seed without deleting it.

Before accepting seed writes, run the index bootstrap with the same MongoDB
environment as the server. Both containers must be on a network that can reach
the hostname configured in `MONGODB_URI`; the Compose network is normally
`deploy_backend`, where MongoDB is reachable as `mongodb:27017`:

```sh
docker run --rm --env-file .env --network deploy_backend \
  --entrypoint /app/bootstrap thesis-server
```

This creates the unique seed `(source, target_key)` and keyword `(source, query)`
indexes idempotently. Existing
duplicates make bootstrap fail; records are never deleted or auto-seeded.

Verified after the package refactor on 2026-11-01 in Docker with MongoDB 7:
56 top-level tests and 207 subtests passed with no skips using
`go test -race -count=1 -coverpkg=./... -coverprofile=... -json ./...`;
`go vet ./...` and `go build ./cmd/server ./cmd/bootstrap` also passed.
The race run used the cached Go 1.27.1/GCC
image plus the existing dependency cache, with module downloads disabled.
Statement coverage was 95.3% for the seed service, 96.9% for its DTO, 92.5% for
its handler, and 86.1% for its MongoDB repository. Tests cover all source config
shapes, strict query/body validation, normalization, immutable ownership/time,
concurrent duplicate inserts, index reruns and dirty-data failure, outages,
caller cancellation, and the production `app.New()` HTTP-to-MongoDB flow.

The production image built successfully. Its `/app/bootstrap` binary created
the index, POST returned `201` with a normalized target and `Location`, and GET
read the same seed back with page metadata. Temporary test containers were
stopped after verification. Authentication remains pending, including for the
new routes.

## Keywords

GET/POST `/api/v1/scrapers/:source/keywords` and PUT
`/api/v1/scrapers/:source/keywords/:keyword_id` implement the keyword contract.
Queries are trimmed, whitespace-collapsed, lowercased, and limited to 1–200 Unicode
characters. Each source owns its keywords; News returns
`422 SOURCE_CAPABILITY_UNSUPPORTED`. Inactive keywords still reserve their query.

POST assigns `origin.type=USER` and an explicit null `origin.topic_id`. PUT changes
only the query and activation state, preserving provenance even for stored Topic
keywords. Topic-derived creation remains part of the future Processor integration.
Lists support activation/origin filters, pagination, and stable sorting. Run the
bootstrap command above before accepting keyword writes.

Verified on 2026-11-01 in Docker with MongoDB 7: all 74 top-level tests and
253 subtests passed with no skips using `go test -race -count=1 -coverpkg=./...
-coverprofile=/results/coverage.out -json ./...`. `go vet ./...` and
`CGO_ENABLED=0 go build ./cmd/server ./cmd/bootstrap` passed. Keyword statement
coverage is 100% for model/service/DTO/routes, 96.2% for the handler, and 94.4%
for the MongoDB repository. Tests include normalized duplicate queries across
sources, racing inserts, immutable Topic provenance, filters/pagination, News
capability rejection, cancellation/outages, index reruns, dirty-data preservation,
and the production HTTP-to-MongoDB flow. Temporary test containers were stopped.

## Module structure

`internal/app` owns the shared MongoDB client and HTTP lifecycle. It calls
`scraper.NewModule()` and mounts the module once at `/api/v1/scrapers`. Scraper
repository/service/handler construction lives in `internal/scraper/module.go`.
`Module.RegisterRoutes()` creates the `/:source` subgroup and aggregates resource
registration from the config, seed-channel, and keyword files in `http/router`.
Those files declare only their resource-relative routes; public URLs are unchanged.
The resource-route split was reverified with the same 56 top-level tests and
207 subtests, race detection, `go vet ./...`, and a `CGO_ENABLED=0` build of both
entry points in Docker with MongoDB 7; there were no failures or skipped tests.

Domain values and business errors live in `scraper/model`; services and their
repository interfaces share the corresponding service files in `scraper/service`;
persistence adapters live in `scraper/mongo`. HTTP is split into
`scraper/http/dto`, `handler`, and `router`.
Services call `github.com/google/uuid v1.6.0` directly for generation and parsing,
enforcing canonical lowercase UUIDv7 input and wrapping generation errors locally.
Resource timestamps remain service-owned; UUID generation uses the library clock.
After removing the UUID wrapper, all 74 top-level tests and 253 subtests passed in Docker with
MongoDB, race detection, vet, and both entry-point builds. `go mod verify` passed.

The child packages do not import the scraper composition root. Tests stay
beside the corresponding code. Module tests verify all eight routes and reject
incomplete modules before registering any routes. See `docs/server-structure.md`
for reading order.

## Run

```sh
docker run --rm --env-file .env --network deploy_backend -p 8080:8080 thesis-server
```

The deployment probes are available at `/healthz` and `/readyz`.
