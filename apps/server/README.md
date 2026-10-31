# Server

The Go server exposes the scraper-control API and runs scraper scheduling and
tracking in one modular monolith process.

## Local configuration

Copy the names from `.env.example` into the process environment. The Go binary
does not load `.env` files directly.

## Docker verification

```sh
docker build --target test -t thesis-server-test .
docker build -t thesis-server .
```

The scraper configuration core can be checked independently of the HTTP server's
dependencies. From this directory, with a cached Go 1.27 image:

```sh
docker run --rm --pull=never --network none \
  -v "$PWD/internal/scraper:/work:ro" -w /work \
  -e GO111MODULE=off -e GOTOOLCHAIN=local -e GOPROXY=off -e GOSUMDB=off \
  golang:alpine sh -c 'go test -count=1 -cover . && go vet .'
```

The MongoDB repository integration tests require a reachable test instance:

```sh
MONGODB_TEST_URI=mongodb://mongodb:27017 go test ./internal/scraper/mongo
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

## Run

```sh
docker run --rm --env-file .env -p 8080:8080 thesis-server
```

The deployment probes are available at `/healthz` and `/readyz`.
