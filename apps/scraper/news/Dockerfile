FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/

WORKDIR /app

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/news /workspace/apps/scraper/news

RUN uv pip install --system \
    /workspace/packages/contracts \
    /workspace/apps/scraper/shared \
    /workspace/apps/scraper/news

# The article ledger lives in /app/tmp; a new named volume mounted there copies this ownership.
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper \
    && mkdir -p /app/tmp && chown scraper:scraper /app/tmp

COPY apps/scraper/news/seeds.json /app/config/seeds.json

USER scraper

EXPOSE 8000

ENTRYPOINT ["uvicorn", "news_scraper.api.app:app"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
