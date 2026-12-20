FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/threads/pyproject.toml /workspace/apps/scraper/threads/pyproject.toml
COPY apps/scraper/threads/src /workspace/apps/scraper/threads/src

RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/threads
# Playwright's bundled Node driver links libatomic, which the slim base image lacks; without it
# `playwright install --with-deps` fails before it can install the browser dependencies itself.
# Xvfb + x11vnc + noVNC (THREADS_REMOTE_DISPLAY=true) allow manual Meta checkpoint recovery.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 xvfb x11vnc novnc python3-websockify \
    && rm -rf /var/lib/apt/lists/* \
    && printf '%s\n' '<!doctype html><meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=true&resize=scale">' \
        > /usr/share/novnc/index.html \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
RUN python -m playwright install --with-deps chromium
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/session /app/tmp && chown scraper:scraper /app/session /app/tmp

COPY apps/scraper/threads/seeds.json /app/config/seeds.json
COPY apps/scraper/threads/keywords.json /app/config/keywords.json
COPY apps/scraper/threads/docker/entrypoint.sh /app/entrypoint.sh
USER scraper
EXPOSE 8000 6080

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "threads_scraper.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
