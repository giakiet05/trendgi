"""Collect at most 10 seeds logged out through the real service, keeping events in memory instead of Kafka.

Run it in a throwaway container with an empty profile (command in REPORT.md):
    python probe.py <output directory> <seed> [<seed> ...]
"""

import json
import sys
from dataclasses import replace
from pathlib import Path

from facebook_scraper.config import load_settings
from facebook_scraper.service import FacebookScraperService
from scraper_shared.logging import configure_logging

MAX_TARGETS = 10


class MemoryPublisher:
    """Accept events like Kafka would and keep the posts."""

    def __init__(self) -> None:
        """Start empty."""

        self.events: list[dict] = []

    def publish_raw_posts(self, events) -> int:
        """Keep the posts and acknowledge all of them."""

        events = list(events)
        self.events += events
        return len(events)

    def publish_source_health(self, event) -> None:
        """Ignore health."""


def main() -> None:
    """Collect the seeds with long gaps and write events.jsonl; the service log goes to stdout."""

    output, seeds = Path(sys.argv[1]), sys.argv[2:]
    if not 1 <= len(seeds) <= MAX_TARGETS:
        raise SystemExit(f"give 1 to {MAX_TARGETS} seeds")
    settings = replace(load_settings(), auth_mode="logged_out", target_delay_min_seconds=12, target_delay_max_seconds=20)
    publisher = MemoryPublisher()
    service = FacebookScraperService(settings, {seed: seed for seed in seeds}, publisher, configure_logging("facebook"))
    try:
        service.run_poll()
    finally:
        service.close()
        (output / "events.jsonl").write_text("".join(json.dumps(event, ensure_ascii=False) + "\n" for event in publisher.events), encoding="utf-8")


if __name__ == "__main__":
    main()
