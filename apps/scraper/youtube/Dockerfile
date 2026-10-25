FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim
COPY --from=uv /uv /uvx /bin/
WORKDIR /app

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/youtube/pyproject.toml /workspace/apps/scraper/youtube/pyproject.toml
COPY apps/scraper/youtube/src /workspace/apps/scraper/youtube/src
RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/youtube
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/tmp && chown scraper:scraper /app/tmp

COPY apps/scraper/youtube/seeds.json /app/config/seeds.json
COPY apps/scraper/youtube/keywords.json /app/config/keywords.json
USER scraper
EXPOSE 8000
ENTRYPOINT ["uvicorn", "youtube_scraper.api.app:app"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
