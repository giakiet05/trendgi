include ../../../make/python.mk

.PHONY: test

## test: unit tests of the scraper-shared workspace member, including its optional api extra (integration tests skip without their env vars)
test:
	uv run --frozen --package scraper-shared --all-extras python -m unittest discover -s tests
