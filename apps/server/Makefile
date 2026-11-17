# CI contract (github.com/giakiet05/ci-templates): `lint` and `test`, optional `test-integration`.

# Pinned here; `go run` verifies it through the Go checksum database. Config: .golangci.yml.
GOLANGCI_LINT := github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.15.0
MONGO_TEST_CONTAINER := thesis-server-mongo-test
MONGO_TEST_PORT := 27018

.PHONY: lint test test-integration

## lint: go vet plus the golangci-lint set
lint:
	go vet ./...
	go run $(GOLANGCI_LINT) run ./...

## test: unit tests with the race detector (MongoDB tests skip without MONGODB_TEST_URI)
test:
	go test -race -count=1 ./...

## test-integration: every test, against a disposable MongoDB 7 container
test-integration:
	docker run --detach --rm --name $(MONGO_TEST_CONTAINER) -p 127.0.0.1:$(MONGO_TEST_PORT):27017 mongo:7.0 >/dev/null
	trap 'docker stop $(MONGO_TEST_CONTAINER) >/dev/null' EXIT; \
	for attempt in $$(seq 1 30); do \
		docker exec $(MONGO_TEST_CONTAINER) mongosh --quiet --eval 'db.adminCommand({ping: 1})' >/dev/null 2>&1 && break; \
		sleep 1; \
	done; \
	MONGODB_TEST_URI=mongodb://127.0.0.1:$(MONGO_TEST_PORT) go test -race -count=1 ./...
