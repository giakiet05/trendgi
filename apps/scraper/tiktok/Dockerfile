FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/tiktok/pyproject.toml /workspace/apps/scraper/tiktok/pyproject.toml
COPY apps/scraper/tiktok/src /workspace/apps/scraper/tiktok/src

RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/tiktok
RUN python -m playwright install --with-deps chromium
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/session /app/tmp && chown scraper:scraper /app/session /app/tmp

COPY apps/scraper/tiktok/seeds.json /app/config/seeds.json
COPY apps/scraper/tiktok/keywords.json /app/config/keywords.json
USER scraper
EXPOSE 8000

ENTRYPOINT ["uvicorn", "tiktok_scraper.api.app:app"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
