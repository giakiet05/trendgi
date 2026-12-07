"""Load typed processor settings from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from trend_contracts import RAW_TOPICS
from trend_contracts.embedding_profiles import load_profiles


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
        trust_remote_code: Let the model run custom code from its repository; does not change vectors.
        profile: Embedding profile the model fields come from; empty when built by hand (tests).
    """

    provider: str
    model: str
    revision: str
    prompt: str
    max_seq_length: int
    batch_size: int
    chunk_size: int
    modal_app: str = "trend-embed"
    trust_remote_code: bool = False
    profile: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> EmbeddingSettings | None:
        """Read `EMBEDDING_*` infrastructure settings and take the model from the default embedding profile.

        Model, revision, prompt and token limit are no longer environment variables: they come from
        `trend_contracts/embedding_profiles.json`, so the server form and the worker agree on every profile.

        Args:
            env: Variable mapping.

        Returns:
            Settings, or None so the worker can still run Preprocessing without an encoder.

        Raises:
            ValueError: The provider is unknown, a variable is invalid, or a retired model variable is set.
        """

        provider = env.get("EMBEDDING_PROVIDER", "").strip()
        if not provider:
            return None
        if provider not in ("modal", "local"):
            raise ValueError("EMBEDDING_PROVIDER must be modal or local")
        retired = [name for name in RETIRED_EMBEDDING_VARIABLES if env.get(name, "").strip()]
        if retired:
            # A stale variable would look like it selects the model while the profile file decides it.
            raise ValueError(f"{', '.join(retired)} moved to embedding profiles; select a profile in the "
                             "processing configuration and remove these variables")
        base = cls(
            provider=provider, model="", revision="", prompt="", max_seq_length=1,
            batch_size=_positive_int(env.get("EMBEDDING_BATCH_SIZE", "32"), "EMBEDDING_BATCH_SIZE"),
            chunk_size=_positive_int(env.get("EMBEDDING_CHUNK_SIZE", "1024"), "EMBEDDING_CHUNK_SIZE"),
            modal_app=env.get("EMBEDDING_MODAL_APP", "trend-embed").strip() or "trend-embed",
        )
        return with_profile(base, load_profiles().default)


# Model variables replaced by embedding profiles in v0.8 (plan section 3.18).
RETIRED_EMBEDDING_VARIABLES = ("EMBEDDING_MODEL", "EMBEDDING_REVISION", "EMBEDDING_PROMPT", "EMBEDDING_MAX_SEQ_LENGTH")


def with_profile(settings: EmbeddingSettings, name: str) -> EmbeddingSettings:
    """Return the settings with model fields taken from a named embedding profile.

    Args:
        settings: Base settings; provider, batch sizes and Modal app are kept.
        name: Profile name.

    Returns:
        Settings of that profile.

    Raises:
        KeyError: The profile is not defined.
    """

    profile = load_profiles().get(name)
    return replace(settings, model=profile.model, revision=profile.revision, prompt=profile.prompt,
                   max_seq_length=profile.max_seq_length, trust_remote_code=profile.trust_remote_code,
                   profile=profile.name)


def embedding_for(settings: EmbeddingSettings, profile: str | None) -> EmbeddingSettings:
    """Resolve the encoder of one run.

    Args:
        settings: Worker settings built from the environment (default profile).
        profile: `ProcessingParameters.embedding_profile`; None keeps the worker settings.

    Returns:
        Settings of the selected profile.

    Raises:
        KeyError: The profile is not defined.
    """

    return settings if not profile else with_profile(settings, profile)


@dataclass(frozen=True)
class LLMSettings:
    """Language model used by ANALYZE_TOPICS; its identity is stored with every analysis.

    The API key is never part of the settings: the OpenAI SDK reads `OPENAI_API_KEY` itself.

    Attributes:
        provider: Only `openai` for now.
        model: Model ID used for both the Decisions and the Responses API.
        reasoning_effort: `reasoning.effort` of the Responses call (Decisions has no such setting).
        max_output_tokens: Output budget of the Responses call, reasoning tokens included.
        timeout_seconds: Per-request timeout.
        reanalyze_jaccard: Re-analyze a topic when the Jaccard similarity of its members to the
            analyzed run drops below this value.
        incoherent_flag_min: Flag a topic as incoherent when P(INCOHERENT) reaches this value.
        concurrency: LLM requests in flight at once in ANALYZE_TOPICS and ANALYZE_TRENDS (`LLM_CONCURRENCY`).
        cache: Reuse stored answers for identical evidence (`LLM_CACHE`, default true); false measures LLM noise.
    """

    provider: str
    model: str
    reasoning_effort: str
    max_output_tokens: int
    timeout_seconds: int
    reanalyze_jaccard: float
    incoherent_flag_min: float
    concurrency: int = 4
    cache: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> LLMSettings | None:
        """Read `LLM_*`; return None when no provider is configured.

        Args:
            env: Variable mapping.

        Returns:
            Settings, or None so ANALYZE_TOPICS skips instead of failing.

        Raises:
            ValueError: The provider or effort is unknown or a variable is missing or invalid.
        """

        provider = env.get("LLM_PROVIDER", "").strip()
        if not provider:
            return None
        if provider != "openai":
            raise ValueError("LLM_PROVIDER must be openai")
        effort = _required(env, "LLM_REASONING_EFFORT")
        if effort not in ("none", "low", "medium", "high", "xhigh", "max"):
            raise ValueError("LLM_REASONING_EFFORT must be none, low, medium, high, xhigh or max")
        return cls(
            provider=provider,
            model=_required(env, "LLM_MODEL"),
            reasoning_effort=effort,
            max_output_tokens=_positive_int(_required(env, "LLM_MAX_OUTPUT_TOKENS"), "LLM_MAX_OUTPUT_TOKENS"),
            timeout_seconds=_positive_int(_required(env, "LLM_TIMEOUT_SECONDS"), "LLM_TIMEOUT_SECONDS"),
            reanalyze_jaccard=_fraction(_required(env, "LLM_REANALYZE_JACCARD"), "LLM_REANALYZE_JACCARD"),
            incoherent_flag_min=_fraction(_required(env, "LLM_INCOHERENT_FLAG_MIN"), "LLM_INCOHERENT_FLAG_MIN"),
            concurrency=_positive_int(env.get("LLM_CONCURRENCY", "4"), "LLM_CONCURRENCY"),
            cache=_flag(env.get("LLM_CACHE", "true"), "LLM_CACHE"),
        )


@dataclass(frozen=True)
class MediaSettings:
    """Read-only access to the archived images in MinIO (S3 API).

    Attributes:
        endpoint: S3 endpoint URL, e.g. `http://media-storage:9000`.
        bucket: Bucket holding `images/sha256/<hash>` objects.
        region: Signing region.
        addressing_style: `path` for MinIO.
        access_key: Read-only access key; never logged.
        secret_key: Matching secret; never logged.
    """

    endpoint: str
    bucket: str
    region: str
    addressing_style: str
    access_key: str
    secret_key: str = field(repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> MediaSettings | None:
        """Read `MEDIA_S3_*` and `PROCESSOR_MEDIA_*`; return None unless endpoint and both keys are set.

        Missing image access only matters when OCR is enabled, so it never prevents the worker from starting.

        Args:
            env: Variable mapping.

        Returns:
            Settings, or None when the processor has no image access.
        """

        endpoint = env.get("MEDIA_S3_ENDPOINT", "").strip()
        access_key = env.get("PROCESSOR_MEDIA_ACCESS_KEY", "").strip()
        secret_key = env.get("PROCESSOR_MEDIA_SECRET_KEY", "").strip()
        if not (endpoint and access_key and secret_key):
            return None
        return cls(endpoint=endpoint, bucket=env.get("MEDIA_S3_BUCKET", "thesis-media").strip() or "thesis-media",
                   region=env.get("MEDIA_S3_REGION", "us-east-1").strip() or "us-east-1",
                   addressing_style=env.get("MEDIA_S3_ADDRESSING_STYLE", "path").strip() or "path",
                   access_key=access_key, secret_key=secret_key)


@dataclass(frozen=True)
class OcrSettings:
    """OCR engine used by EXTRACT_OCR; its identity is stored with every result.

    Attributes:
        provider: Only `modal` (app `packages/modal-apps/ocr.py`).
        model: Pinned engine tag the app must report, e.g. `ppocrv6-tiny-det+vietocr-vgg_seq2seq@fe8c3a7`.
        modal_app: Deployed Modal app name.
        chunk_size: Images per remote call and per bulk write.
    """

    provider: str
    model: str
    modal_app: str
    chunk_size: int

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> OcrSettings | None:
        """Read `OCR_*`; return None when no provider is configured.

        Args:
            env: Variable mapping.

        Returns:
            Settings, or None so EXTRACT_OCR skips.

        Raises:
            ValueError: The provider is unknown or a variable is invalid.
        """

        provider = env.get("OCR_PROVIDER", "").strip()
        if not provider:
            return None
        if provider != "modal":
            raise ValueError("OCR_PROVIDER must be modal")
        return cls(provider=provider, model=_required(env, "OCR_MODEL"),
                   modal_app=env.get("OCR_MODAL_APP", "trend-ocr").strip() or "trend-ocr",
                   chunk_size=_positive_int(env.get("OCR_CHUNK_SIZE", "16"), "OCR_CHUNK_SIZE"))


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
        llm: Topic analysis model; None makes ANALYZE_TOPICS skip.
        ocr: OCR engine; None makes EXTRACT_OCR skip.
        media: Image storage access; required with `ocr`.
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
    llm: LLMSettings | None = None
    ocr: OcrSettings | None = None
    media: MediaSettings | None = None
    clustering_engine: str = "auto"
    spark_clustering_min_docs: int = 5000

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
            llm=LLMSettings.from_env(env),
            ocr=OcrSettings.from_env(env),
            media=MediaSettings.from_env(env),
            clustering_engine=_clustering_engine(env.get("PROCESSOR_CLUSTERING_ENGINE", "auto")),
            spark_clustering_min_docs=_non_negative_int(
                env.get("PROCESSOR_SPARK_CLUSTERING_MIN_DOCS", "5000"),
                "PROCESSOR_SPARK_CLUSTERING_MIN_DOCS",
            ),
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


def _non_negative_int(value: str, name: str) -> int:
    """Parse a non-negative integer setting or raise ValueError naming the variable."""

    try:
        number = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a non-negative integer") from error
    if number < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return number


def _clustering_engine(value: str) -> str:
    """Parse `PROCESSOR_CLUSTERING_ENGINE` (`auto`, `spark`, or `local`)."""

    engine = value.strip().lower() or "auto"
    if engine not in ("auto", "spark", "local"):
        raise ValueError("PROCESSOR_CLUSTERING_ENGINE must be auto, spark, or local")
    return engine


def _flag(value: str, name: str) -> bool:
    """Parse `true`/`false` (also `1`/`0`, `yes`/`no`, any case) or raise ValueError naming the variable."""

    text = value.strip().lower()
    if text in ("true", "1", "yes"):
        return True
    if text in ("false", "0", "no"):
        return False
    raise ValueError(f"{name} must be true or false")


def _fraction(value: str, name: str) -> float:
    """Parse a number in `[0, 1]` or raise ValueError naming the variable."""

    try:
        number = float(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a number between 0 and 1") from error
    if not 0.0 <= number <= 1.0:
        raise ValueError(f"{name} must be a number between 0 and 1")
    return number
