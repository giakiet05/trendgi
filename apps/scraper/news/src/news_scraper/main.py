"""Compose and run one News scraper poll."""

from __future__ import annotations

import argparse
import logging
from dataclasses import replace
from pathlib import Path

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus, Source

from news_scraper.config import load_seeds, load_settings
from news_scraper.ledger import ArticleLedger
from news_scraper.service import NewsScraperService


def _parser() -> argparse.ArgumentParser:
    """Build the one-poll command-line interface."""

    parser = argparse.ArgumentParser(description="Collect configured Vietnamese RSS publishers into Kafka")
    parser.add_argument("--publisher", action="append", help="Publisher seed name; repeat to select several. Default: all")
    parser.add_argument("--limit-per-feed", type=int, help="Override NEWS_LIMIT_PER_FEED for this poll")
    parser.add_argument("--output-dir", type=Path, help="Optional root for a JSONL mirror, such as /app/tmp")
    return parser


def main() -> int:
    """Load configuration, run one poll, and return a health-sensitive exit code."""

    parser = _parser()
    args = parser.parse_args()
    logger = configure_logging(Source.NEWS)
    publisher: KafkaPublisher | None = None
    try:
        settings = load_settings()
        if args.limit_per_feed is not None:
            if args.limit_per_feed < 0:
                parser.error("--limit-per-feed cannot be negative")
            settings = replace(settings, limit_per_feed=args.limit_per_feed)
        seeds = load_seeds(settings.seeds_path)
        publisher = KafkaPublisher(
            KafkaConfig(
                bootstrap_servers=settings.kafka_bootstrap_servers,
                client_id=settings.kafka_client_id,
                delivery_timeout_seconds=settings.kafka_delivery_timeout_seconds,
            )
        )
        service = NewsScraperService(settings, seeds, publisher, logger, ledger=ArticleLedger(settings.ledger_path))
        result = service.run_poll(args.publisher, args.output_dir)
        return 0 if result.status is HealthStatus.HEALTHY else 1
    except (OSError, ValueError, PublishError, PollExecutionError) as error:
        log_event(
            logger,
            logging.ERROR,
            "poll_crashed",
            source="news",
            error_code=type(error).__name__,
        )
        return 1
    finally:
        if publisher is not None:
            try:
                publisher.close()
            except PublishError as error:
                log_event(
                    logger,
                    logging.ERROR,
                    "publisher_close_failed",
                    source="news",
                    error_code=type(error).__name__,
                )


if __name__ == "__main__":
    raise SystemExit(main())
