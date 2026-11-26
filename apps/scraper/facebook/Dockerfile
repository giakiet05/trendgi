FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/
WORKDIR /app

# Patchright's bundled Node driver links libatomic, which the slim base image lacks. Xvfb gives the
# visible (non-headless) Chrome a display: probes saw no challenge with a real window on Xvfb.
# x11vnc + noVNC (FACEBOOK_REMOTE_DISPLAY=true) let an operator sign the headless server's Chrome in
# from a browser, as TikTok's viewer does (ADR-0017, ADR-0028).
RUN apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 xvfb x11vnc novnc python3-websockify \
    && rm -rf /var/lib/apt/lists/* \
    && printf '%s\n' '<!doctype html><meta http-equiv="refresh" content="0; url=vnc.html?autoconnect=true&resize=scale">' \
        > /usr/share/novnc/index.html \
    && mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
COPY apps/scraper/facebook/pyproject.toml /tmp/facebook-pyproject.toml
# Google Chrome stable is installed through Patchright at the system path its `chrome` channel uses.
RUN DRIVER_SPEC="$(python -c 'import tomllib; dependencies = tomllib.load(open("/tmp/facebook-pyproject.toml", "rb"))["project"]["dependencies"]; print(next(item for item in dependencies if item.startswith("patchright")))')" \
    && uv pip install --system "$DRIVER_SPEC" \
    && python -m patchright install --with-deps chrome \
    && rm -rf /var/lib/apt/lists/*

COPY packages/contracts /workspace/packages/contracts
COPY apps/scraper/shared /workspace/apps/scraper/shared
COPY apps/scraper/facebook/pyproject.toml /workspace/apps/scraper/facebook/pyproject.toml
COPY apps/scraper/facebook/src /workspace/apps/scraper/facebook/src

RUN uv pip install --system /workspace/packages/contracts /workspace/apps/scraper/shared /workspace/apps/scraper/facebook
RUN groupadd --gid 1000 scraper && useradd --create-home --uid 1000 --gid 1000 scraper && mkdir -p /app/session /app/tmp && chown scraper:scraper /app/session /app/tmp

COPY apps/scraper/facebook/seeds.json /app/config/seeds.json
COPY apps/scraper/facebook/keywords.json /app/config/keywords.json
COPY apps/scraper/facebook/docker/entrypoint.sh /app/entrypoint.sh
USER scraper
EXPOSE 8000 6080

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["uvicorn", "facebook_scraper.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
