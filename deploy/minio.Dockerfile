FROM golang:1.26-bookworm@sha256:116d58cbd88c1297624acc6e967a060012422bacf9930927e23fb719189c6f36 AS build

RUN git clone --depth 1 --branch RELEASE.2025-10-15T17-29-55Z https://github.com/minio/minio.git /src
WORKDIR /src
RUN test "$(git rev-parse --short=7 HEAD)" = "9e49d5e"
RUN --mount=type=cache,target=/go/pkg/mod --mount=type=cache,target=/root/.cache/go-build \
    export CGO_ENABLED=0 MINIO_RELEASE=RELEASE && \
    go build -trimpath -tags kqueue \
      -ldflags "$(go run buildscripts/gen-ldflags.go 2025-10-15T17:29:55Z)" \
      -o /out/minio .

FROM minio/minio@sha256:14cea493d9a34af32f524e538b8346cf79f3321eff8e708c1e2960462bd8936e
COPY --from=build /out/minio /usr/bin/minio
COPY --from=build /src/LICENSE /licenses/LICENSE
COPY --from=build /src/CREDITS /licenses/CREDITS
LABEL version="RELEASE.2025-10-15T17-29-55Z"
