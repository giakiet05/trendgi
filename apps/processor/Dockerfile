FROM ghcr.io/astral-sh/uv:0.12.24 AS uv

FROM python:3.14-slim

COPY --from=uv /uv /uvx /bin/

# Bump to the current date when the CI image scan reports a fixed CVE in a Debian package: the
# cached layer below otherwise keeps the old package. Pinning package versions instead would break
# the build once Debian drops them from the archive.
ARG APT_REFRESH=2026-11-22

# Spark 4.2 runs on Java 17/21; procps provides `ps` used by Spark launcher scripts.
RUN echo "apt refresh ${APT_REFRESH}" \
    && apt-get update \
    && apt-get install -y --no-install-recommends openjdk-21-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*

COPY packages/contracts /workspace/packages/contracts
COPY apps/processor/pyproject.toml apps/processor/uv.lock /workspace/apps/processor/

# uv's cache lives in a BuildKit cache mount, never in a layer: left in place it added ~1.5GB of
# downloaded archives to the image. A mount is a separate filesystem, so packages are copied, not hardlinked.
ENV UV_LINK_MODE=copy

# Install third-party dependencies exactly as locked (hash-checked) in a cacheable layer.
# On linux/arm64, packages without prebuilt wheels (e.g. hdbscan) compile from source and need
# build-essential temporarily; purging it in the same layer keeps the runtime image slim.
ARG TARGETARCH
RUN --mount=type=cache,target=/root/.cache/uv \
    if [ "${TARGETARCH}" = "arm64" ]; then \
        apt-get update && apt-get install -y --no-install-recommends build-essential; \
    fi \
    && cd /workspace/apps/processor \
    && uv export --frozen --no-emit-project --no-emit-package trend-contracts --no-header -o /tmp/requirements.txt \
    && uv pip install --system --require-hashes -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && if [ "${TARGETARCH}" = "arm64" ]; then \
        apt-get purge -y --auto-remove build-essential && rm -rf /var/lib/apt/lists/*; \
    fi

# Resolve the Kafka connector (must match pyspark==4.2.0 / Scala 2.13) at build time so runs need no Maven access.
ARG SPARK_KAFKA_PACKAGE=org.apache.spark:spark-sql-kafka-0-10_2.13:4.2.0
RUN python -c "from pyspark.sql import SparkSession; SparkSession.builder.master('local[1]').config('spark.jars.packages', '${SPARK_KAFKA_PACKAGE}').config('spark.jars.ivy', '/tmp/ivy').getOrCreate().stop()" \
    && mkdir -p /opt/spark-jars \
    # Keep only JARs PySpark does not already bundle (Hadoop, lz4, snappy... ship with pyspark itself).
    && cp /tmp/ivy/jars/org.apache.spark_spark-sql-kafka-0-10_*.jar \
          /tmp/ivy/jars/org.apache.spark_spark-token-provider-kafka-0-10_*.jar \
          /tmp/ivy/jars/org.apache.kafka_kafka-clients-*.jar \
          /tmp/ivy/jars/org.apache.commons_commons-pool2-*.jar /opt/spark-jars/ \
    && rm -rf /tmp/ivy

# Application code last, so editing source does not re-resolve dependencies or JARs.
COPY apps/processor/src /workspace/apps/processor/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install --system --no-deps /workspace/packages/contracts /workspace/apps/processor

RUN groupadd --gid 1000 processor && useradd --create-home --uid 1000 --gid 1000 processor

ENV PROCESSOR_SPARK_JARS_DIR=/opt/spark-jars \
    PYSPARK_PYTHON=python \
    PYTHONUNBUFFERED=1

WORKDIR /app
USER processor

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PROCESSOR_HTTP_PORT\",\"8000\")}/healthz',timeout=2)" || exit 1
ENTRYPOINT ["python", "-m", "trend_processor"]
CMD ["serve"]
