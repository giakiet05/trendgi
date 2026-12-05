"""Time consecutive polls of one scraper against real sources without publishing anything.

Each poll runs through the real service (browser or HTTP collection, parsing, batching) with an in-memory
publisher, so nothing reaches Kafka or the database. With `--ledger` the target ledger lives in a temporary
file: the first poll reads the full `max_age_hours` window and the following polls only the ledger window.
Older images without ledger support run with `--ledger` omitted.

Usage (inside a scraper image):
    python probe.py SOURCE [--polls N] [--ledger PATH] [--targets T1,T2,...]
Prints one JSON line per poll (`probe_poll`) with duration and counters.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from scraper_shared.logging import configure_logging


class MemoryPublisher:
    """Keep raw and health events in memory instead of sending them to Kafka."""

    def __init__(self) -> None:
        """Start with empty event lists."""

        self.raw: list[object] = []
        self.health: list[object] = []

    def publish_raw_posts(self, events) -> int:
        """Retain raw events and acknowledge all of them.

        @param events: Raw post events produced by the poll.
        @returns: Number of retained events.
        """

        records = list(events)
        self.raw.extend(records)
        return len(records)

    def publish_source_health(self, event) -> None:
        """Retain one source health event."""

        self.health.append(event)

    def is_ready(self, timeout: float = 1) -> bool:
        """Report readiness without a broker."""

        return True


def build(source: str, publisher: MemoryPublisher, ledger_path: Path | None):
    """Build the source's service the way its CLI does, adding a ledger when supported.

    @param source: threads, tiktok, facebook or youtube.
    @param publisher: In-memory publisher.
    @param ledger_path: Ledger file, or None to run without one.
    @returns: (service, default target names, needs start/close).
    """

    logger = configure_logging(source)
    extra: dict[str, object] = {}
    if ledger_path is not None:
        from scraper_shared.ledger import TargetLedger
        extra["ledger"] = TargetLedger(ledger_path)
    if source == "youtube":
        from youtube_scraper.api_client import YouTubeApiClient
        from youtube_scraper.config import load_keywords, load_seeds, load_settings
        from youtube_scraper.service import YouTubeScraperService
        settings = load_settings()
        seeds = load_seeds(settings.seeds_path)
        client = YouTubeApiClient(settings.api_key, settings.request_timeout_seconds)
        return YouTubeScraperService(settings, seeds, client, publisher, logger, keywords=load_keywords(settings.keywords_path),
                                     **extra), list(seeds), False
    if source == "threads":
        from threads_scraper.config import load_keywords, load_seeds, load_settings
        from threads_scraper.service import ThreadsScraperService
        settings = load_settings()
        seeds = load_seeds(settings.seeds_path)
        return ThreadsScraperService(settings, seeds, publisher, logger, keywords=load_keywords(settings.keywords_path),
                                     **extra), list(seeds), False
    if source == "tiktok":
        from tiktok_scraper.config import load_keywords, load_seeds, load_settings
        from tiktok_scraper.service import TikTokScraperService
        settings = load_settings()
        seeds = load_seeds(settings.seeds_path)
        return TikTokScraperService(settings, seeds, publisher, logger, keywords=load_keywords(settings.keywords_path),
                                    **extra), list(seeds), True
    if source == "facebook":
        from facebook_scraper.config import load_keywords, load_seeds, load_settings
        from facebook_scraper.service import FacebookScraperService
        settings = load_settings()
        seeds = load_seeds(settings.seeds_path)
        return FacebookScraperService(settings, seeds, publisher, logger, keywords=load_keywords(settings.keywords_path),
                                      **extra), list(seeds), True
    raise ValueError(f"unknown source {source}")


def main() -> int:
    """Run the requested polls and print a JSON line per poll.

    @returns: Zero when every poll finished, one when a poll raised.
    """

    parser = argparse.ArgumentParser()
    parser.add_argument("source")
    parser.add_argument("--polls", type=int, default=2)
    parser.add_argument("--ledger", type=Path, default=None)
    parser.add_argument("--targets", default="")
    args = parser.parse_args()
    publisher = MemoryPublisher()
    service, defaults, managed = build(args.source, publisher, args.ledger)
    targets = [name for name in args.targets.split(",") if name] or defaults
    if managed:
        service.start()
    status = 0
    try:
        for index in range(1, args.polls + 1):
            before = len(publisher.raw)
            started = time.monotonic()
            try:
                result = service.run_poll(targets)
                summary = {"status": str(result.status), "targets_requested": result.targets_requested,
                           "targets_failed": getattr(result, "targets_failed", None), "items_published": result.items_published}
            except Exception as error:  # report and continue: a failed poll is a probe result too
                status = 1
                summary = {"error": type(error).__name__, "code": getattr(error, "code", None)}
            print(json.dumps({"event": "probe_poll", "source": args.source, "poll": index, "ledger": args.ledger is not None,
                              "seconds": round(time.monotonic() - started, 1), "raw_events": len(publisher.raw) - before,
                              "targets": len(targets), **summary}, default=str), flush=True)
    finally:
        if managed:
            service.close()
    return status


if __name__ == "__main__":
    sys.exit(main())
