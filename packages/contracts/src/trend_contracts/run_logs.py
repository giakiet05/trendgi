"""Capture worker log records of one run into bounded batches for the dashboard (ADR-0021).

The handler is shared by the processor (which writes batches to MongoDB) and the
scrapers (which keep them in memory for the server to pull). It only depends on
the standard library; each worker supplies its own sink.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import Any, Protocol, TextIO

RUN_LOG_LINE_LIMIT = 5000
"""Lines kept per run before records below WARNING are dropped (v0.5 plan Q2)."""

RUN_LOG_RETENTION_DAYS = 14
"""Days a stored line lives before the TTL index removes it (v0.5 plan Q1)."""

_MAX_MESSAGE_CHARS = 2000
_MAX_EXCEPTION_CHARS = 8000
_MAX_FIELD_CHARS = 500
# Attributes every LogRecord has; anything else came from `extra=` and is kept as a field.
_RECORD_ATTRIBUTES = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "taskName"}


class RunLogSink(Protocol):
    """Destination for batches of run log entries."""

    def write(self, entries: list[dict[str, Any]]) -> None:
        """Persist entries in order.

        Args:
            entries: Entries built by `RunLogHandler`.

        Raises:
            Exception: Any failure; the handler counts the batch as lost.
        """


def _field_value(value: object) -> object:
    """Return a JSON-safe, bounded representation of an `extra=` value."""

    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Mapping):
        return {str(k): _field_value(v) for k, v in list(value.items())[:50]}
    if isinstance(value, list | tuple):
        return [_field_value(v) for v in value[:50]]
    return str(value)[:_MAX_FIELD_CHARS]


class RunLogHandler(logging.Handler):
    """Buffer the records of one run and hand them to a sink in batches.

    A batch is flushed when it reaches `batch_size` lines or when `flush_seconds`
    passed since the last flush, and on `close()`. After `limit` lines (counting
    lines already stored for the run, `used`) records below WARNING are dropped
    and counted; WARNING and above are kept up to twice the limit. A failing
    sink never raises into the run: the lost lines are counted and reported on
    `fallback` (stdout already carries every record through the JSON handler).
    """

    def __init__(
        self,
        sink: RunLogSink,
        context: Mapping[str, object],
        *,
        limit: int = RUN_LOG_LINE_LIMIT,
        used: int = 0,
        batch_size: int = 50,
        flush_seconds: float = 2.0,
        clock: Callable[[], float] = time.monotonic,
        fallback: TextIO | None = None,
    ) -> None:
        """Configure the handler; it accepts records at INFO and above.

        Args:
            sink: Batch destination.
            context: Fields stamped on every entry (for example run_id, step, attempt).
            limit: Lines kept per run before lower-level records are dropped.
            used: Lines the run already stored (earlier steps or attempts).
            batch_size: Lines per batch.
            flush_seconds: Maximum age of a buffered line before a flush on the next record.
            clock: Monotonic seconds, injectable for tests.
            fallback: Stream for the lost-lines report; defaults to stdout.

        Raises:
            ValueError: A size or interval is not positive, or `used` is negative.
        """

        if limit < 1 or batch_size < 1 or flush_seconds <= 0 or used < 0:
            raise ValueError("limit, batch_size and flush_seconds must be positive and used non-negative")
        super().__init__(logging.INFO)
        self._sink = sink
        self._context = dict(context)
        self._limit = limit
        self._hard_limit = limit * 2
        self._kept = used
        self._batch_size = batch_size
        self._flush_seconds = flush_seconds
        self._clock = clock
        self._fallback = fallback
        self._buffer: list[dict[str, Any]] = []
        self._last_flush = clock()
        self._io_lock = threading.Lock()
        self.dropped = 0
        self.lost = 0

    def entry(self, record: logging.LogRecord) -> dict[str, Any]:
        """Build the stored entry for a record.

        Args:
            record: Log record.

        Returns:
            Entry with context, UTC time, level, logger, message, fields and exception.
        """

        fields = {key: _field_value(value) for key, value in vars(record).items()
                  if key not in _RECORD_ATTRIBUTES and key not in self._context and value is not None}
        exception = None
        if record.exc_info is not None:
            exception = logging.Formatter().formatException(record.exc_info)[:_MAX_EXCEPTION_CHARS]
        return {
            **self._context,
            "at": datetime.fromtimestamp(record.created, timezone.utc),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage()[:_MAX_MESSAGE_CHARS],
            "fields": fields,
            "exception": exception,
        }

    def emit(self, record: logging.LogRecord) -> None:
        """Buffer one record, dropping it when the run is over its line limit.

        Args:
            record: Log record at INFO or above.
        """

        try:
            entry = self.entry(record)
        except Exception:
            self.handleError(record)
            return
        flush = False
        with self.lock:
            limit = self._limit if record.levelno < logging.WARNING else self._hard_limit
            if self._kept >= limit:
                self.dropped += 1
                return
            self._kept += 1
            self._buffer.append(entry)
            flush = len(self._buffer) >= self._batch_size or self._clock() - self._last_flush >= self._flush_seconds
        if flush:
            self.flush()

    def flush(self) -> None:
        """Hand the buffered entries to the sink; count them as lost on failure."""

        with self.lock:
            batch, self._buffer = self._buffer, []
            self._last_flush = self._clock()
        if not batch:
            return
        # One writer at a time keeps batches in order when records arrive from several threads.
        with self._io_lock:
            try:
                self._sink.write(batch)
            except Exception as error:
                self.lost += len(batch)
                stream = self._fallback or sys.stdout
                stream.write(f'{{"level":"WARNING","event":"run log batch lost","lines":{len(batch)},'
                             f'"lost_total":{self.lost},"error_type":"{type(error).__name__}"}}\n')

    def close(self) -> None:
        """Record how many lines were dropped, flush the rest and release the handler."""

        with self.lock:
            if self.dropped:
                self._buffer.append({
                    **self._context, "at": datetime.now(timezone.utc), "level": "WARNING", "logger": "run_logs",
                    "message": f"run log limit of {self._limit} lines reached; {self.dropped} lines dropped",
                    "fields": {"dropped": self.dropped, "limit": self._limit}, "exception": None,
                })
                self.dropped = 0
        self.flush()
        super().close()


class MemoryRunLogSink:
    """Keep entries in memory with increasing sequence numbers, for workers without a database."""

    def __init__(self) -> None:
        """Create an empty sink."""

        self._lock = threading.Lock()
        self._entries: list[dict[str, Any]] = []

    def write(self, entries: list[dict[str, Any]]) -> None:
        """Append entries, numbering them from 1.

        Args:
            entries: Entries in order.
        """

        with self._lock:
            for entry in entries:
                self._entries.append({**entry, "seq": len(self._entries) + 1})

    def read(self, after: int = 0, limit: int = 500) -> list[dict[str, Any]]:
        """Return entries whose sequence number is greater than `after`.

        Args:
            after: Last sequence number the reader already has.
            limit: Maximum entries returned.

        Returns:
            Entries in sequence order.
        """

        with self._lock:
            return [dict(entry) for entry in self._entries[max(after, 0):max(after, 0) + max(limit, 0)]]

    def __len__(self) -> int:
        """Return the number of stored entries."""

        with self._lock:
            return len(self._entries)
