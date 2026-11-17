# CI contract (github.com/giakiet05/ci-templates): `lint` and `test`, optional `ci-setup`.

.PHONY: ci-setup lint test

## ci-setup: install locked dependencies once before lint and test (run by CI; locally use npm ci)
ci-setup:
	npm ci --ignore-scripts --no-fund

## lint: ESLint plus the TypeScript type check
lint:
	npm run lint
	npm run typecheck

## test: unit and component tests (Playwright e2e runs separately, see README)
test:
	npm test
