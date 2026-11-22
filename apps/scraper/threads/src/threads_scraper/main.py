"""Compose the one-poll Threads CLI with environment configuration and Kafka."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.media import archive_from_environment
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus, Source

from threads_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
)
from threads_scraper.errors import BrowserError
from threads_scraper.service import ThreadsScraperService


def main() -> int:
    """Run selected profiles and queries once and return zero only for a healthy poll."""

    parser = argparse.ArgumentParser(description="Collect authenticated Threads profiles and keyword results into Kafka")
    parser.add_argument("--target", action="append", help="Configured profile or keyword target ID; repeat to select several")
    parser.add_argument("--keyword", action="append", help="Search a query; combine with --target to collect both")
    parser.add_argument("--output-dir", type=Path, help="Optional diagnostic JSONL output root")
    args = parser.parse_args()
    logger = configure_logging(Source.THREADS)
    publisher = None
    try:
        settings = load_settings()
        seeds = load_seeds(settings.seeds_path)
        keywords = load_keywords(settings.keywords_path)
        selected = args.target
        if args.keyword:
            extra = {keyword_target(value): keyword_target(value).removeprefix("keyword:") for value in args.keyword}
            keywords.update(extra)
            selected = [*(selected or []), *extra]
        publisher = KafkaPublisher(KafkaConfig(
            settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds,
        ))
        result = ThreadsScraperService(settings, seeds, publisher, logger, keywords=keywords, archiver=archive_from_environment()).run_poll(selected, args.output_dir)
        return 0 if result.status is HealthStatus.HEALTHY else 1
    except (OSError, ValueError, BrowserError, PublishError, PollExecutionError) as error:
        log_event(
            logger, logging.ERROR, "poll_crashed", source=Source.THREADS,
            error_code=getattr(error, "code", type(error).__name__),
        )
        return 1
    finally:
        if publisher is not None:
            try:
                publisher.close()
            except PublishError:
                log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.THREADS, error_code="PUBLISH_FAILED")
