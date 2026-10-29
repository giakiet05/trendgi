# Multi-stage Go build
FROM golang:1.27-alpine AS base

WORKDIR /app
COPY go.mod go.sum* ./
RUN go mod download

FROM base AS test
COPY . .
RUN go test ./...

FROM base AS builder

COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -ldflags="-w -s" -o /app/server ./cmd/server

FROM alpine:3.21
RUN apk --no-cache add ca-certificates tzdata
WORKDIR /app
COPY --from=builder /app/server /app/server

EXPOSE 8080
USER nobody
ENTRYPOINT ["/app/server"]
