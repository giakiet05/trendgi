include ../../../make/python.mk

.PHONY: test

## test: offline unit tests of the facebook-scraper workspace member (no browser, no network)
# The image copies seeds.json/keywords.json to /app/config; tests read the committed files instead.
test: export FACEBOOK_SEEDS_PATH := seeds.json
test: export FACEBOOK_KEYWORDS_PATH := keywords.json
test:
	uv run --frozen --package facebook-scraper python -m unittest discover -s tests
