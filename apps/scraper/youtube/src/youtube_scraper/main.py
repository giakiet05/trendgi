"""Compose the one-poll YouTube CLI using the same control conventions as Threads."""

import argparse
import logging
from pathlib import Path

from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.media import archive_from_environment
from scraper_shared.outcomes import PollExecutionError
from trend_contracts import HealthStatus, Source

from youtube_scraper.api_client import YouTubeApiClient
from youtube_scraper.config import (
    keyword_target,
    load_keywords,
    load_seeds,
    load_settings,
)
from youtube_scraper.errors import YouTubeError
from youtube_scraper.service import YouTubeScraperService
from youtube_scraper.transcripts import transcript_factory_from_environment


def main() -> int:
    """Run selected channels/queries and return zero only for a healthy acknowledged poll."""

    parser = argparse.ArgumentParser(description="Collect YouTube uploads and keyword results into Kafka")
    parser.add_argument("--target", action="append", help="Configured channel or keyword ID; repeat to select several")
    parser.add_argument("--keyword", action="append", help="Ad-hoc keyword query; repeat or combine with --target")
    parser.add_argument("--output-dir", type=Path, help="Optional JSONL mirror root such as /app/tmp")
    args = parser.parse_args()
    logger = configure_logging(Source.YOUTUBE)
    publisher = None
    try:
        settings = load_settings()
        transcript_factory = transcript_factory_from_environment()
        seeds = load_seeds(settings.seeds_path)
        keywords = load_keywords(settings.keywords_path)
        selected = args.target
        if args.keyword:
            extra = {keyword_target(value): keyword_target(value).removeprefix("keyword:") for value in args.keyword}
            keywords.update(extra)
            selected = [*(selected or []), *extra]
        client = YouTubeApiClient(settings.api_key, settings.request_timeout_seconds)
        publisher = KafkaPublisher(KafkaConfig(settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds))
        result = YouTubeScraperService(settings, seeds, client, publisher, logger, keywords=keywords, archiver=archive_from_environment(), transcript_factory=transcript_factory).run_poll(selected, args.output_dir)
        return 0 if result.status is HealthStatus.HEALTHY else 1
    except (OSError, ValueError, YouTubeError, PublishError, PollExecutionError) as error:
        log_event(logger, logging.ERROR, "poll_crashed", source=Source.YOUTUBE, error_code=getattr(error, "code", type(error).__name__))
        return 1
    finally:
        if publisher is not None:
            try:
                publisher.close()
            except PublishError:
                log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.YOUTUBE, error_code="PUBLISH_FAILED")
