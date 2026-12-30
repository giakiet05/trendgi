"""Write structured JSON processor logs to standard output."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Mapping
from datetime import datetime, timezone

_CONTEXT_FIELDS = ("run_id", "step", "attempt", "topic", "partition", "offset", "reason", "counts", "error_type", "peak_rss_mb")


class JsonFormatter(logging.Formatter):
    """Format one log record as a single JSON line without content payloads."""

    def format(self, record: logging.LogRecord) -> str:
        """Render UTC time, level, logger, event and known context fields.

        Args:
            record: Standard logging record; context comes from `extra=`.

        Returns:
            Compact JSON string.
        """

        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for field in _CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)


LOG_LEVEL_ENV = "PROCESSOR_LOG_LEVEL"
_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


def log_level_from_env(env: Mapping[str, str] | None = None) -> int:
    """Read `PROCESSOR_LOG_LEVEL` (DEBUG, INFO, WARNING, ERROR; default INFO).

    Args:
        env: Variable mapping; defaults to `os.environ`.

    Returns:
        Logging level number.

    Raises:
        ValueError: The value is not a supported level name.
    """

    env = os.environ if env is None else env
    name = env.get(LOG_LEVEL_ENV, "INFO").strip().upper() or "INFO"
    if name not in _LEVELS:
        raise ValueError(f"{LOG_LEVEL_ENV} must be one of {', '.join(_LEVELS)}")
    return logging.getLevelNamesMapping()[name]


def configure_logging(level: int | None = None) -> None:
    """Attach one JSON stdout handler to the `trend_processor` logger tree.

    Executors call this too; they read the same variable from their environment.
    An invalid variable falls back to INFO here because the CLI validates it first.

    Args:
        level: Minimum level; defaults to `PROCESSOR_LOG_LEVEL`.
    """

    if level is None:
        try:
            level = log_level_from_env()
        except ValueError:
            level = logging.INFO
    logger = logging.getLogger("trend_processor")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
