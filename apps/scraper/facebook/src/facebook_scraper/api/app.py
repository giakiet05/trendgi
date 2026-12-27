"""Compose Facebook HTTP dependencies around one service-lifetime browser runtime."""

from __future__ import annotations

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

from facebook_scraper.api.routes import ApiRuntime, router
from facebook_scraper.api.session import LoginState, session_router
from facebook_scraper.api.worker import PollManager
from facebook_scraper.config import load_settings
from facebook_scraper.refresh import RefreshLedger
from facebook_scraper.service import FacebookScraperService


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize config, Kafka and the worker; close accepted work and Chrome on shutdown."""

    logger = configure_logging(Source.FACEBOOK)
    settings = load_settings()
    publisher = KafkaPublisher(KafkaConfig(
        settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds,
    ))
    service = FacebookScraperService(settings, {}, publisher, logger, archiver=archive_from_environment(configured=True),
                                     ledger=TargetLedger.from_environment(),
                                     refresh=RefreshLedger.in_directory(settings.report_root, settings.refresh_per_day, settings.refresh_per_poll))
    manager = None
    try:
        await asyncio.to_thread(service.start)
        manager = PollManager(service, logger, source=Source.FACEBOOK)
        await manager.start()
        application.state.runtime = ApiRuntime(manager, publisher, Source.FACEBOOK,
                                               runtime_defaults=runtime_defaults(Source.FACEBOOK, settings))
        application.state.facebook_login = LoginState(service, logger)
        yield
    finally:
        if manager is not None:
            await manager.stop()
        await asyncio.to_thread(service.close)
        try:
            await asyncio.to_thread(publisher.close)
        except PublishError:
            log_event(logger, logging.ERROR, "publisher_close_failed", source=Source.FACEBOOK, error_code="PUBLISH_FAILED")


app = FastAPI(title="Facebook Scraper Internal API", lifespan=_lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
app.include_router(session_router)
