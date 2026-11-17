include ../../../make/python.mk

.PHONY: test

## test: unit tests of the news-scraper workspace member (integration tests skip without their env vars)
test:
	uv run --frozen --package news-scraper python -m unittest discover -s tests
