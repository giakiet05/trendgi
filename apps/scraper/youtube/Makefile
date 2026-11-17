include ../../../make/python.mk

.PHONY: test

## test: unit tests of the youtube-scraper workspace member (integration tests skip without their env vars)
# The image copies seeds.json/keywords.json to /app/config; tests read the committed files instead.
test: export YOUTUBE_SEEDS_PATH := seeds.json
test: export YOUTUBE_KEYWORDS_PATH := keywords.json
test:
	uv run --frozen --package youtube-scraper python -m unittest discover -s tests
