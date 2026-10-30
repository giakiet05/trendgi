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

The scraper configuration core uses only the standard library and can be checked
independently of the HTTP server's dependencies. From this directory, with a
cached Go 1.27 image:

```sh
docker run --rm --pull=never --network none \
  -v "$PWD/internal/scraper:/work:ro" -w /work \
  -e GO111MODULE=off -e GOTOOLCHAIN=local -e GOPROXY=off -e GOSUMDB=off \
  golang:alpine sh -c 'go test -count=1 -cover . && go vet .'
```

Verified on 2026-10-30 with Go 1.27.1 in Docker: all 9 test groups passed;
statement coverage was 98.6%, and `go vet` passed. `go test -race -count=1 .`
also passed in an offline image combining the cached Go 1.27 toolchain with the
cached Bookworm image's GCC. These checks cover the scraper core only, without a
MongoDB adapter or HTTP route integration.

## Run

```sh
docker run --rm --env-file .env -p 8080:8080 thesis-server
```

The deployment probes are available at `/healthz` and `/readyz`.
