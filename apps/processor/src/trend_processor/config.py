"""Load typed processor settings from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from trend_contracts import RAW_TOPICS


@dataclass(frozen=True)
class MongoTarget:
    """Picklable MongoDB connection details shipped to Spark executors.

    Attributes:
        uri: MongoDB connection string; never logged.
        database: Database name holding processor collections.
        batch_size: Maximum documents per bulk write or `$in` lookup.
        timeout_ms: Server selection timeout for driver and executor clients.
    """

    uri: str
    database: str
    batch_size: int
    timeout_ms: int = 10_000


@dataclass(frozen=True)
class EmbeddingSettings:
    """Encoder used by the Processing stage; its identity is stored with every vector.

    Attributes:
        provider: `modal` (GPU app `packages/modal-apps/embed.py`) or `local` (sentence-transformers in process).
        model: Hugging Face model ID.
        revision: Pinned model commit hash, so vectors stay reproducible.
        prompt: Instruction prefix; empty for models that need none.
        max_seq_length: Token limit applied by the encoder.
        batch_size: Encoder batch size.
        chunk_size: Documents per encode call and per bulk write.
        modal_app: Deployed Modal app name.
    """

    provider: str
    model: str
    revision: str
    prompt: str
    max_seq_length: int
    batch_size: int
    chunk_size: int
    modal_app: str = "trend-embed"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> EmbeddingSettings | None:
        """Read `EMBEDDING_*`; return None when no provider is configured.

        Args:
            env: Variable mapping.

        Returns:
            Settings, or None so the worker can still run Preprocessing without an encoder.

        Raises:
            ValueError: The provider is unknown or a required variable is missing or invalid.
        """

        provider = env.get("EMBEDDING_PROVIDER", "").strip()
        if not provider:
            return None
        if provider not in ("modal", "local"):
            raise ValueError("EMBEDDING_PROVIDER must be modal or local")
        return cls(
            provider=provider,
            model=_required(env, "EMBEDDING_MODEL"),
            revision=_required(env, "EMBEDDING_REVISION"),
            # .env files cannot hold raw newlines; instruction prompts end with one.
            prompt=env.get("EMBEDDING_PROMPT", "").replace("\\n", "\n"),
            max_seq_length=_positive_int(env.get("EMBEDDING_MAX_SEQ_LENGTH", "512"), "EMBEDDING_MAX_SEQ_LENGTH"),
            batch_size=_positive_int(env.get("EMBEDDING_BATCH_SIZE", "32"), "EMBEDDING_BATCH_SIZE"),
            chunk_size=_positive_int(env.get("EMBEDDING_CHUNK_SIZE", "1024"), "EMBEDDING_CHUNK_SIZE"),
            modal_app=env.get("EMBEDDING_MODAL_APP", "trend-embed").strip() or "trend-embed",
        )


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for one processor process.

    Attributes:
        mongo: MongoDB target shared by driver and executors.
        kafka_bootstrap_servers: Kafka bootstrap list used for watermarks and Spark reads.
        raw_topics: Raw event topics consumed by ingest runs.
        spark_master: Spark master URL, e.g. `local[*]` or `spark://host:7077`.
        spark_jars: Extra JAR paths (Kafka connector) passed to `spark.jars`.
        spark_conf: Extra Spark properties, e.g. driver/executor memory and cores.
        kafka_timeout_seconds: Timeout for Kafka metadata and watermark requests.
        http_port: Port of the private job API.
        spark_idle_seconds: Stop the shared Spark session after this long without a job.
        embedding: Processing-stage encoder; None disables Processing steps.
    """

    mongo: MongoTarget
    kafka_bootstrap_servers: str
    raw_topics: tuple[str, ...]
    spark_master: str
    spark_jars: tuple[str, ...]
    spark_conf: tuple[tuple[str, str], ...] = ()
    kafka_timeout_seconds: float = 10.0
    http_port: int = 8000
    spark_idle_seconds: int = 300
    embedding: EmbeddingSettings | None = None

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        """Build settings from environment variables.

        Args:
            env: Variable mapping; defaults to `os.environ`.

        Returns:
            Validated settings.

        Raises:
            ValueError: A required variable is missing or a number is invalid.
        """

        env = os.environ if env is None else env
        batch_size = _positive_int(env.get("PROCESSOR_WRITE_BATCH_SIZE", "500"), "PROCESSOR_WRITE_BATCH_SIZE")
        topics = tuple(topic.strip() for topic in env.get("PROCESSOR_RAW_TOPICS", ",".join(RAW_TOPICS)).split(",") if topic.strip())
        if not topics:
            raise ValueError("PROCESSOR_RAW_TOPICS must list at least one topic")
        jars_dir = env.get("PROCESSOR_SPARK_JARS_DIR", "").strip()
        jars = tuple(sorted(str(path) for path in Path(jars_dir).glob("*.jar"))) if jars_dir else ()
        return cls(
            mongo=MongoTarget(
                uri=_required(env, "PROCESSOR_MONGODB_URI"),
                database=env.get("PROCESSOR_MONGODB_DATABASE", "trend_detection").strip() or "trend_detection",
                batch_size=batch_size,
                timeout_ms=_positive_int(env.get("PROCESSOR_MONGODB_TIMEOUT_MS", "10000"), "PROCESSOR_MONGODB_TIMEOUT_MS"),
            ),
            kafka_bootstrap_servers=_required(env, "KAFKA_BOOTSTRAP_SERVERS"),
            raw_topics=topics,
            spark_master=env.get("SPARK_MASTER", "local[*]").strip() or "local[*]",
            spark_jars=jars,
            spark_conf=parse_spark_conf(env.get("PROCESSOR_SPARK_CONF", "")),
            kafka_timeout_seconds=_positive_int(env.get("PROCESSOR_KAFKA_TIMEOUT_SECONDS", "10"),
                                                "PROCESSOR_KAFKA_TIMEOUT_SECONDS"),
            http_port=_positive_int(env.get("PROCESSOR_HTTP_PORT", "8000"), "PROCESSOR_HTTP_PORT"),
            spark_idle_seconds=_positive_int(env.get("PROCESSOR_SPARK_IDLE_SECONDS", "300"), "PROCESSOR_SPARK_IDLE_SECONDS"),
            embedding=EmbeddingSettings.from_env(env),
        )


def parse_spark_conf(value: str) -> tuple[tuple[str, str], ...]:
    """Parse `PROCESSOR_SPARK_CONF`: semicolon-separated `spark.key=value` pairs.

    Example: `spark.driver.memory=4g; spark.executor.memory=2g; spark.executor.cores=2`.

    Args:
        value: Raw variable value; empty means no extra properties.

    Returns:
        Ordered `(key, value)` pairs.

    Raises:
        ValueError: A pair is malformed, its key is not a `spark.` property, or a key repeats.
    """

    pairs: list[tuple[str, str]] = []
    for entry in value.split(";"):
        entry = entry.strip()
        if not entry:
            continue
        key, separator, setting = entry.partition("=")
        key, setting = key.strip(), setting.strip()
        if not separator or not key.startswith("spark.") or not setting:
            raise ValueError("PROCESSOR_SPARK_CONF entries must look like spark.key=value")
        if any(existing == key for existing, _ in pairs):
            raise ValueError(f"PROCESSOR_SPARK_CONF repeats {key}")
        pairs.append((key, setting))
    return tuple(pairs)


def _required(env: Mapping[str, str], name: str) -> str:
    """Return a non-empty variable or raise ValueError naming it (never its value)."""

    value = env.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is required")
    return value


def _positive_int(value: str, name: str) -> int:
    """Parse a positive integer setting or raise ValueError naming the variable."""

    try:
        number = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if number < 1:
        raise ValueError(f"{name} must be a positive integer")
    return number
