"""Run one bounded TikTok poll against real pages without publishing to Kafka.

Used to verify the CAPTCHA settle/frame changes end to end: the configured solver must clear any
challenge on its own (manual waiting is expected to be disabled through TIKTOK_CHALLENGE_WAIT_SECONDS=0).
Collected events are kept in memory and only their counts are reported.

Usage (inside the scraper image, with a display): python probe.py TARGET [TARGET ...]
"""

import json
import sys
from pathlib import Path

from scraper_shared.logging import configure_logging
from trend_contracts import Source

from tiktok_scraper.config import load_keywords, load_seeds, load_settings
from tiktok_scraper.service import TikTokScraperService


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


def main(targets: list[str]) -> int:
    """Run one poll for ``targets`` and print a JSON summary.

    @param targets: Configured seed IDs or ``keyword:...`` targets.
    @returns: Zero when the poll ends healthy, one otherwise.
    """

    logger = configure_logging(Source.TIKTOK)
    settings = load_settings()
    publisher = MemoryPublisher()
    service = TikTokScraperService(settings, load_seeds(settings.seeds_path), publisher, logger,
                                   keywords=load_keywords(settings.keywords_path))
    service.start()
    try:
        result = service.run_poll(targets, Path("/tmp/probe-report"))
    finally:
        service.close()
    summary = {"status": str(result.status), "raw_events": len(publisher.raw), "poll_id": result.poll_id,
               "targets_requested": result.targets_requested, "targets_failed": result.targets_failed,
               "items_published": result.items_published}
    print(json.dumps({"event": "probe_summary", **summary}, default=str), flush=True)
    return 0 if result.targets_failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
