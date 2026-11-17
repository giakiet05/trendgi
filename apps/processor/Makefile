include ../../make/python.mk

.PHONY: test test-integration

## test: unit tests in the locked environment (same discovery root as docker-compose.test.yml)
test:
	cd tests && uv run --frozen --project .. python -m unittest discover -s unit

## test-integration: unit + integration tests against an isolated Kafka and MongoDB
test-integration:
	docker compose -f docker-compose.test.yml up --build --abort-on-container-exit --exit-code-from processor-test processor-test; \
	status=$$?; \
	docker compose -f docker-compose.test.yml down; \
	exit $$status
