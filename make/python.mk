# Shared Make rules for the Python projects (processor, scrapers). Include it from a project's
# Makefile; rules run in that project's directory. Lint rules live in /ruff.toml.
#
# CI contract (github.com/giakiet05/ci-templates): every app Makefile defines `lint` and `test`.

# Ruff is pinned here and run through uvx, so no project gains a dev dependency for it.
RUFF := uvx ruff@0.17.5

.PHONY: lint

## lint: bug- and security-focused checks for this project's sources and tests
lint:
	$(RUFF) check .
