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

## Run

```sh
docker run --rm --env-file .env -p 8080:8080 thesis-server
```

The deployment probes are available at `/healthz` and `/readyz`.
