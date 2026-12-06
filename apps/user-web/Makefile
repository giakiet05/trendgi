# CI contract (github.com/giakiet05/ci-templates): `lint` and `test`, optional `ci-setup`.

.PHONY: ci-setup lint test

## ci-setup: install locked dependencies once before lint and test
ci-setup:
	npm ci --ignore-scripts --no-fund

## lint: a full Astro build; it fails on template, import and syntax errors
lint:
	npm run build

## test: unit tests of the pure modules with the Node test runner
test:
	npm test
