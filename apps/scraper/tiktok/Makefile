include ../../../make/python.mk

.PHONY: ci-setup test

## ci-setup: install the locked Playwright's Chromium and its system libraries (as the Dockerfile does)
ci-setup:
	uv run --frozen --package tiktok-scraper python -m playwright install --with-deps chromium

## test: unit tests of the tiktok-scraper workspace member (integration tests skip without their env vars)
# The image copies seeds.json/keywords.json to /app/config; tests read the committed files instead.
test: export TIKTOK_SEEDS_PATH := seeds.json
test: export TIKTOK_KEYWORDS_PATH := keywords.json
test:
	uv run --frozen --package tiktok-scraper python -m unittest discover -s tests
