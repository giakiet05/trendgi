"""Compose the one-poll Facebook CLI with environment configuration and Kafka."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus, Source

from facebook_scraper.browser import login
from facebook_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
    normalize_page,
)
from facebook_scraper.errors import BrowserError
from facebook_scraper.service import FacebookScraperService


def main() -> int:
    """Run the selected Pages and queries once.

    @returns: 0 only for a HEALTHY poll, 1 otherwise.
    """

    parser = argparse.ArgumentParser(description="Collect public Facebook Pages and keyword permalinks into Kafka (never logs in)")
    parser.add_argument("--target", action="append", help="Configured Page name or keyword target ID; repeat to select several")
    parser.add_argument("--page", action="append", help="Collect an extra Page by name, or a public Group as groups/<id>; combine freely")
    parser.add_argument("--keyword", action="append", help="Search an extra query; combine freely")
    parser.add_argument("--output-dir", type=Path, help="Optional diagnostic JSONL output root")
    parser.add_argument("--login", action="store_true",
                        help="Open the persistent profile in a visible window so an operator signs in once (nothing is collected)")
    args = parser.parse_args()
    logger = configure_logging(Source.FACEBOOK)
    publisher = None
    service = None
    try:
        settings = load_settings()
        if args.login:
            if args.target or args.page or args.keyword:
                parser.error("--login cannot be combined with collection targets")
            return 0 if login(settings, logger) else 1
        seeds = load_seeds(settings.seeds_path)
        keywords = load_keywords(settings.keywords_path)
        selected = list(args.target or [])
        for value in args.page or []:
            seeds[normalize_page(value)] = normalize_page(value)
            selected.append(normalize_page(value))
        for value in args.keyword or []:
            keywords[keyword_target(value)] = keyword_target(value).removeprefix("keyword:")
            selected.append(keyword_target(value))
        publisher = KafkaPublisher(KafkaConfig(settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds))
        service = FacebookScraperService(settings, seeds, publisher, logger, keywords=keywords)
        service.start()
        result = service.run_poll(selected or None, args.output_dir)
        return 0 if result.status is HealthStatus.HEALTHY else 1
    except (OSError, ValueError, BrowserError, PublishError, PollExecutionError) as error:
        log_event(logger, logging.ERROR, "poll_crashed", source=Source.FACEBOOK, error_code=getattr(error, "code", type(error).__name__))
        return 1
    finally:
        if service is not None:
            service.close()
        if publisher is not None:
            try:
                publisher.close()
            except PublishError:
                log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.FACEBOOK, error_code="PUBLISH_FAILED")
