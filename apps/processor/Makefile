include ../../make/python.mk

.PHONY: test test-integration

## test: unit tests in the locked environment (same discovery root as docker-compose.test.yml)
test:
	cd tests && uv run --frozen --project .. python -m unittest discover -s unit

# CI (GitHub Actions sets CI=true) also imports the registry layer cache; see docker-compose.test.ci.yml.
TEST_COMPOSE := -f docker-compose.test.yml
ifeq ($(CI),true)
TEST_COMPOSE += -f docker-compose.test.ci.yml
endif

## test-integration: integration tests against an isolated Kafka and MongoDB (unit tests run in `test`)
test-integration:
	docker compose $(TEST_COMPOSE) up --build --abort-on-container-exit --exit-code-from processor-test processor-test; \
	status=$$?; \
	docker compose $(TEST_COMPOSE) down; \
	exit $$status
