"""Remember when each target was last collected so scheduled polls only re-read recent posts.

A target that completed recently does not need its whole `max_age_hours` window again: posts older than the
last success were already published, and only recent posts still gain interactions worth re-observing. The
ledger is one small JSON file on the scraper's persistent `/app/tmp` volume, keyed by target name.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

logger = logging.getLogger("scraper.ledger")

DEFAULT_PATH = "/app/tmp/target-ledger.json"
# Posts younger than this are always re-read so their interactions keep updating (social engagement mostly
# settles within a day); 0 turns the ledger off and every poll reads the full `max_age_hours` window.
DEFAULT_REFRESH_HOURS = 24
# Extra hours before the last success, covering clock skew and posts that appeared late in the feed.
OVERLAP_HOURS = 6
MAX_TARGETS = 10_000


class TargetLedger:
    """Thread-safe map of target name to the start time of its last completed poll.

    Attributes:
        path: JSON file, or None when the ledger is disabled.
        refresh_hours: Hours always re-read for a known target.
    """

    def __init__(self, path: Path | None, refresh_hours: int = DEFAULT_REFRESH_HOURS) -> None:
        """Bind the ledger file; it is read on first use, so startup touches no file.

        Args:
            path: JSON file location, or None to disable the ledger.
            refresh_hours: Hours always re-read for a known target; must not be negative.

        Raises:
            ValueError: `refresh_hours` is negative.
        """

        if refresh_hours < 0:
            raise ValueError("refresh_hours must not be negative")
        self.path = path if refresh_hours > 0 else None
        self.refresh_hours = refresh_hours
        self._lock = threading.Lock()
        self._entries: dict[str, datetime] | None = None if self.path is not None else {}

    @classmethod
    def from_environment(cls) -> "TargetLedger":
        """Build the ledger from `SCRAPER_LEDGER_PATH` and `SCRAPER_REFRESH_HOURS`.

        An empty path disables it. A missing parent directory (tests, local runs without the volume) also
        disables it, so the scraper behaves exactly as before.

        Returns:
            Configured ledger.

        Raises:
            ValueError: `SCRAPER_REFRESH_HOURS` is not a non-negative integer.
        """

        raw_hours = os.getenv("SCRAPER_REFRESH_HOURS", str(DEFAULT_REFRESH_HOURS)).strip()
        try:
            hours = int(raw_hours)
        except ValueError:
            raise ValueError("SCRAPER_REFRESH_HOURS must be a non-negative integer") from None
        raw_path = os.getenv("SCRAPER_LEDGER_PATH", DEFAULT_PATH).strip()
        path = Path(raw_path) if raw_path else None
        if path is not None and not path.parent.is_dir():
            logger.warning("target ledger disabled: directory missing", extra={"error_code": "LEDGER_DIRECTORY_MISSING"})
            path = None
        return cls(path, hours)

    @property
    def enabled(self) -> bool:
        """Tell whether known targets get a shorter window."""

        return self.path is not None

    def _loaded(self) -> dict[str, datetime]:
        """Return the entries, reading the file once; call with the lock held."""

        if self._entries is None:
            self._entries = self._load(self.path) if self.path is not None else {}
        return self._entries

    @staticmethod
    def _load(path: Path) -> dict[str, datetime]:
        """Read the JSON file into aware UTC times; an unreadable or corrupt file starts empty."""

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as error:
            logger.warning("target ledger unreadable; starting empty",
                           extra={"error_code": "LEDGER_UNREADABLE", "exception_type": type(error).__name__})
            return {}
        entries: dict[str, datetime] = {}
        for name, value in (raw.items() if isinstance(raw, dict) else ()):
            try:
                parsed = datetime.fromisoformat(str(value))
            except ValueError:
                continue
            entries[str(name)] = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        return entries

    def max_age_hours(self, target: str, max_age_hours: int, now: datetime | None = None) -> int:
        """Return the age window to read for one target.

        Args:
            target: Target name as the poll command gives it.
            max_age_hours: Configured full window; 0 means no age limit.
            now: Current time (UTC); defaults to the real clock.

        Returns:
            `max_age_hours` for an unknown target or a disabled ledger; otherwise the hours since the last
            success plus the overlap, at least `refresh_hours` and never more than `max_age_hours`.
        """

        if not self.enabled:
            return max_age_hours
        with self._lock:
            last = self._loaded().get(target)
        if last is None:
            return max_age_hours
        elapsed = ((now or datetime.now(timezone.utc)) - last) / timedelta(hours=1)
        hours = max(self.refresh_hours, int(elapsed) + 1 + OVERLAP_HOURS)
        return hours if max_age_hours == 0 else min(max_age_hours, hours)

    def record(self, targets: Iterable[str], started_at: datetime) -> None:
        """Mark targets as collected by a poll that started at `started_at`, then persist atomically.

        Call it only after the poll's events were delivered: recording earlier could skip posts whose
        publication failed. Write failures are logged and ignored; the next poll then reads a full window.

        Args:
            targets: Targets that completed in that poll.
            started_at: Aware start time of the poll.
        """

        names, path = list(targets), self.path
        if path is None or not names:
            return
        with self._lock:
            entries = self._loaded()
            for name in names:
                current = entries.get(name)
                if current is None or started_at > current:
                    entries[name] = started_at
            if len(entries) > MAX_TARGETS:
                # Keep the most recent targets; seeds removed long ago are the ones dropped.
                entries = self._entries = dict(sorted(entries.items(), key=lambda item: item[1], reverse=True)[:MAX_TARGETS])
            payload = {name: when.isoformat() for name, when in sorted(entries.items())}
        self._write(path, payload)

    @staticmethod
    def _write(path: Path, payload: dict[str, str]) -> None:
        """Replace the file through a temporary file in the same directory."""

        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False,
                                             prefix=".ledger-", suffix=".tmp") as handle:
                json.dump(payload, handle, separators=(",", ":"))
                temporary = Path(handle.name)
            os.replace(temporary, path)
        except OSError as error:
            logger.warning("target ledger not saved", extra={"error_code": "LEDGER_WRITE_FAILED",
                                                             "exception_type": type(error).__name__})
