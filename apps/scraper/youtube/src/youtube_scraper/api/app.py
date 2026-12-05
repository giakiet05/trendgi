"""Compose YouTube HTTP dependencies without consuming API quota during startup."""

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from scraper_shared.api.commands import runtime_defaults
from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.ledger import TargetLedger
from scraper_shared.logging import configure_logging, log_event
from scraper_shared.media import archive_from_environment
from trend_contracts import Source

from youtube_scraper.api.routes import ApiRuntime, router
from youtube_scraper.api.worker import PollManager
from youtube_scraper.api_client import YouTubeApiClient
from youtube_scraper.config import load_settings
from youtube_scraper.service import YouTubeScraperService
from youtube_scraper.transcripts import transcript_factory_from_environment


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize local configuration and Kafka; drain commands and close on shutdown."""

    logger = configure_logging(Source.YOUTUBE)
    settings = load_settings()
    transcript_factory = transcript_factory_from_environment()
    publisher = KafkaPublisher(KafkaConfig(settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds))
    try:
        service = YouTubeScraperService(
            settings, {}, YouTubeApiClient(settings.api_key, settings.request_timeout_seconds),
            publisher, logger, archiver=archive_from_environment(configured=True), transcript_factory=transcript_factory,
            ledger=TargetLedger.from_environment(),
        )
        manager = PollManager(service, logger, source=Source.YOUTUBE)
        await manager.start()
        application.state.runtime = ApiRuntime(manager, publisher, Source.YOUTUBE, None if settings.api_key else "api_key_missing", runtime_defaults=runtime_defaults(Source.YOUTUBE, settings))
        try:
            yield
        finally:
            await manager.stop()
    finally:
        try:
            await asyncio.to_thread(publisher.close)
        except PublishError:
            log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.YOUTUBE, error_code="PUBLISH_FAILED")


app = FastAPI(title="YouTube Scraper Internal API", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
