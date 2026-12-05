"""Write bounded, structured scraper operational logs to standard output."""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from trend_contracts import Source

from scraper_shared.diagnostics import safe_target


class JsonFormatter(logging.Formatter):
    """Format an operational event as one JSON line without content payloads."""

    def format(self, record: logging.LogRecord) -> str:
        """Include UTC time, severity, service, poll ID, and bounded context."""

        payload = {
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "source": getattr(record, "source", None),
            "poll_id": getattr(record, "poll_id", None),
            "event": record.getMessage(),
        }
        for field in ("target_id", "error_code", "item_count", "response_count", "http_status",
                      "application_code", "invalid_response_count", "empty_response_count", "response_item_count",
                      "response_candidate_count", "browsing_action_count", "browsing_scroll_count", "captcha_kind",
                      "attempt", "provider_message", "settle_seconds", "in_frame", "window_hours", "browser_diagnostic",
                      "failure_diagnostic"):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info is not None:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def configure_logging(source: str, level: int = logging.INFO) -> logging.Logger:
    """Configure one source logger with a JSON stdout handler."""

    try:
        Source(source)
    except ValueError as error:
        raise ValueError("Unknown scraper source") from error
    logger = logging.getLogger(f"scraper.{source}")
    logger.setLevel(level)
    logger.propagate = False
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    return logger


def log_event(
    logger: logging.Logger,
    level: int,
    event: str,
    *,
    source: str,
    poll_id: str | None = None,
    target_id: str | None = None,
    error_code: str | None = None,
    item_count: int | None = None,
) -> None:
    """Log only named operational fields, leaving credentials and post text out."""

    try:
        Source(source)
    except ValueError as error:
        raise ValueError("Log event and source must be valid") from error
    if not event.strip():
        raise ValueError("Log event and source must be valid")
    logger.log(
        level,
        event,
        extra={"source": source, "poll_id": poll_id, "target_id": safe_target(target_id), "error_code": error_code, "item_count": item_count},
    )
