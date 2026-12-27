"""Remember which articles Kafka already confirmed, so each run publishes only new or edited ones.

RSS feeds return the same articles for days. The ledger keeps one fingerprint of title and text per
article identity in a small JSON file on the scraper's `/app/tmp` volume. It is a cache, not a queue:
losing it only republishes the current age window once.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trend_contracts import RawPostEvent

logger = logging.getLogger("scraper.news")

# Retention when no age window is configured: every item is eligible then, so only its last sighting ages.
DEFAULT_RETENTION_HOURS = 168


def fingerprint(event: RawPostEvent) -> str:
    """Return a stable digest of the article fields whose change must be published again.

    Args:
        event: Validated News event.

    Returns:
        Hex digest of title and text; discovery metadata, tags and images do not affect it.
    """

    content = event["content"]
    payload = json.dumps([content["title"], content["text"]], ensure_ascii=False)
    return hashlib.blake2b(payload.encode("utf-8"), digest_size=16).hexdigest()


class ArticleLedger:
    """Map of article identity to its last confirmed fingerprint and the time its retention counts from.

    Not thread-safe: only the thread that owns a poll may use it, and the poll manager runs one poll at a time.

    Attributes:
        path: JSON file, or None to remember articles only until the process ends.
    """

    def __init__(self, path: Path | None = None) -> None:
        """Bind the file; it is read on first use, so startup touches no file.

        Args:
            path: JSON file location, or None for a memory-only ledger.
        """

        self.path = path
        self._entries: dict[str, tuple[str, datetime]] | None = None

    def _loaded(self) -> dict[str, tuple[str, datetime]]:
        """Return the entries, reading the file once per process."""

        if self._entries is None:
            self._entries = self._load(self.path) if self.path is not None else {}
        return self._entries

    @staticmethod
    def _load(path: Path) -> dict[str, tuple[str, datetime]]:
        """Read the file; a missing, unreadable or corrupt one starts empty and malformed entries are dropped."""

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("article ledger must be a JSON object")
        except FileNotFoundError:
            logger.info("article_ledger_missing", extra={"source": "news"})
            return {}
        except (OSError, ValueError, RecursionError) as error:
            logger.warning("article_ledger_unreadable", extra={"source": "news", "error_code": type(error).__name__})
            return {}
        entries: dict[str, tuple[str, datetime]] = {}
        for identity, value in raw.items():
            try:
                digest, kept_from = value
                parsed = datetime.fromisoformat(kept_from)
            except (TypeError, ValueError):
                continue
            if isinstance(digest, str) and parsed.tzinfo is not None:
                entries[identity] = (digest, parsed)
        if len(entries) < len(raw):
            logger.warning("article_ledger_entries_dropped", extra={"source": "news", "item_count": len(raw) - len(entries)})
        return entries

    def is_published(self, event: RawPostEvent) -> bool:
        """Tell whether Kafka already confirmed this article with the same title and text.

        Args:
            event: Validated News event.

        Returns:
            False for a new or edited article.
        """

        entry = self._loaded().get(event["external_id"])
        return entry is not None and entry[0] == fingerprint(event)

    def record(self, events: Iterable[RawPostEvent], now: datetime, *, aged_by_publication: bool) -> None:
        """Remember articles Kafka confirmed, or refresh ones that are still in a feed unchanged.

        Args:
            events: Confirmed or unchanged News events.
            now: Aware time of the poll.
            aged_by_publication: Count retention from `published_at`, as the age window does. Undated
                articles, and every article when the window is off, count from `now` instead: they stay
                eligible as long as a feed lists them.
        """

        entries = self._loaded()
        for event in events:
            published = event["published_at"] if aged_by_publication else None
            kept_from = datetime.fromisoformat(published) if published else now
            # A wrong date in the future must not keep an entry forever.
            entries[event["external_id"]] = (fingerprint(event), min(kept_from, now))

    def save(self, now: datetime, max_age_hours: int) -> None:
        """Drop entries older than the age window, then replace the file atomically.

        A write failure is logged and ignored: this process still remembers, and a restart republishes.

        Args:
            now: Aware time of the poll.
            max_age_hours: Configured age window; 0 (no window) keeps `DEFAULT_RETENTION_HOURS`.
        """

        oldest = now - timedelta(hours=max_age_hours or DEFAULT_RETENTION_HOURS)
        self._entries = {identity: entry for identity, entry in self._loaded().items() if entry[1] >= oldest}
        if self.path is None:
            return
        payload = {identity: (digest, kept_from.astimezone(timezone.utc).isoformat())
                   for identity, (digest, kept_from) in self._entries.items()}
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent, delete=False,
                                             prefix=".article-ledger-", suffix=".tmp") as handle:
                temporary = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
            os.replace(temporary, self.path)
        except OSError as error:
            logger.warning("article_ledger_not_saved", extra={"source": "news", "error_code": type(error).__name__})
            if temporary is not None:
                temporary.unlink(missing_ok=True)
