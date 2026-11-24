FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright
WORKDIR /app

# Playwright's bundled Node driver links libatomic, which the slim base image lacks; without it
# `playwright install --with-deps` fails before it can install the browser dependencies itself.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 && rm -rf /var/lib/apt/lists/*

# Optional remote display (TIKTOK_REMOTE_DISPLAY=true): a virtual X server, a VNC server and the noVNC
# web client, so an operator can complete a CAPTCHA in the scraper's visible Chromium from a browser.
RUN apt-get update \
    && apt-get install -y --no-install-recommends xvfb x11vnc novnc python3-websockify \
    && rm -rf /var/lib/apt/lists/* \
    && printf '%s\n' '<!doctype html><meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=true&resize=scale">' \
        > /usr/share/novnc/index.html \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
COPY apps/scraper/tiktok/pyproject.toml /tmp/tiktok-pyproject.toml
# Both drivers (TIKTOK_BROWSER_ENGINE): Playwright's bundled Chromium is the default browser, and
# Google Chrome stable (TIKTOK_BROWSER_CHANNEL=chrome) is installed through Patchright, which places
# it at the system path both drivers resolve for that channel.
RUN DRIVER_SPECS="$(python -c 'import tomllib; dependencies = tomllib.load(open("/tmp/tiktok-pyproject.toml", "rb"))["project"]["dependencies"]; print(" ".join(item for item in dependencies if item.startswith(("playwright", "patchright"))))')" \
    && uv pip install --system $DRIVER_SPECS \
    && python -m playwright install --with-deps chromium \
    && python -m patchright install --with-deps chrome \
    && rm -rf /var/lib/apt/lists/*

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/tiktok/pyproject.toml /workspace/apps/scraper/tiktok/pyproject.toml
COPY apps/scraper/tiktok/src /workspace/apps/scraper/tiktok/src

RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/tiktok
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/session /app/tmp && chown scraper:scraper /app/session /app/tmp

COPY apps/scraper/tiktok/seeds.json /app/config/seeds.json
COPY apps/scraper/tiktok/keywords.json /app/config/keywords.json
COPY apps/scraper/tiktok/docker/entrypoint.sh /app/entrypoint.sh
USER scraper
EXPOSE 8000 6080

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
