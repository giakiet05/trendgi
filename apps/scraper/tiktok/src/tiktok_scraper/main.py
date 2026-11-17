"""Compose the one-poll TikTok CLI with environment configuration and Kafka."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.media import archive_from_environment
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus, Source

from tiktok_scraper.browser import setup_session
from tiktok_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
)
from tiktok_scraper.errors import BrowserError
from tiktok_scraper.service import TikTokScraperService
from tiktok_scraper.transcripts import transcript_factory_from_environment


def main() -> int:
    """Run selected profiles and queries once and return zero only for a healthy poll."""

    parser = argparse.ArgumentParser(description="Collect public TikTok profiles and keyword results into Kafka")
    parser.add_argument("--setup-session", action="store_true", help="Open a bounded visible window for manual login or verification")
    parser.add_argument("--target", action="append", help="Configured profile or keyword target ID; repeat to select several")
    parser.add_argument("--keyword", action="append", help="Search a query; combine with --target to collect both")
    parser.add_argument("--output-dir", type=Path, help="Optional diagnostic JSONL output root")
    args = parser.parse_args()
    logger = configure_logging(Source.TIKTOK)
    publisher = None
    service = None
    try:
        settings = load_settings()
        transcript_factory = transcript_factory_from_environment()
        if args.setup_session:
            if args.target or args.keyword:
                parser.error("--setup-session cannot be combined with collection targets")
            setup_session(settings)
            return 0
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
        service = TikTokScraperService(settings, seeds, publisher, logger, keywords=keywords, archiver=archive_from_environment(), transcript_factory=transcript_factory)
        service.start()
        result = service.run_poll(selected, args.output_dir)
        return 0 if result.status is HealthStatus.HEALTHY else 1
    except (OSError, ValueError, BrowserError, PublishError, PollExecutionError) as error:
        log_event(
            logger, logging.ERROR, "poll_crashed", source=Source.TIKTOK,
            error_code=getattr(error, "code", type(error).__name__),
        )
        return 1
    finally:
        if service is not None:
            service.close()
        if publisher is not None:
            try:
                publisher.close()
            except PublishError:
                log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.TIKTOK, error_code="PUBLISH_FAILED")
