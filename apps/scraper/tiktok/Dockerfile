FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app

# Playwright's bundled Node driver links libatomic, which the slim base image lacks; without it
# `playwright install --with-deps` fails before it can install the browser dependencies itself.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*
COPY apps/scraper/tiktok/pyproject.toml /tmp/tiktok-pyproject.toml
RUN PLAYWRIGHT_SPEC="$(python -c 'import tomllib; dependencies = tomllib.load(open("/tmp/tiktok-pyproject.toml", "rb"))["project"]["dependencies"]; print(next(item for item in dependencies if item.startswith("playwright")))')" \
    && uv pip install --system "$PLAYWRIGHT_SPEC" \
    && python -m playwright install --with-deps chromium

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/tiktok/pyproject.toml /workspace/apps/scraper/tiktok/pyproject.toml
COPY apps/scraper/tiktok/src /workspace/apps/scraper/tiktok/src

RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/tiktok
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/session /app/tmp && chown scraper:scraper /app/session /app/tmp

COPY apps/scraper/tiktok/seeds.json /app/config/seeds.json
COPY apps/scraper/tiktok/keywords.json /app/config/keywords.json
USER scraper
EXPOSE 8000

ENTRYPOINT ["uvicorn", "tiktok_scraper.api.app:app"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
