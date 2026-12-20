"""Compose Threads HTTP dependencies without opening a browser during startup."""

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

from threads_scraper.api.routes import ApiRuntime, router
from threads_scraper.api.session import LoginState, session_router
from threads_scraper.api.worker import PollManager
from threads_scraper.config import load_settings
from threads_scraper.service import ThreadsScraperService


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize config, Kafka, and worker; close accepted work on shutdown."""

    logger = configure_logging(Source.THREADS)
    settings = load_settings()
    publisher = KafkaPublisher(KafkaConfig(
        settings.kafka_bootstrap_servers, settings.kafka_client_id, settings.kafka_delivery_timeout_seconds,
    ))
    service = ThreadsScraperService(settings, {}, publisher, logger, archiver=archive_from_environment(configured=True),
                                    ledger=TargetLedger.from_environment())
    manager = PollManager(service, logger, source=Source.THREADS)
    await manager.start()
    setup_problem = None
    if not settings.username or (
        not settings.password and not (settings.session_dir / ".authenticated").is_file()
    ):
        setup_problem = "credentials_missing"
    application.state.runtime = ApiRuntime(manager, publisher, Source.THREADS, setup_problem, runtime_defaults=runtime_defaults(Source.THREADS, settings))
    application.state.threads_login = LoginState(service, logger)
    try:
        yield
    finally:
        await manager.stop()
        try:
            await asyncio.to_thread(publisher.close)
        except PublishError:
            log_event(
                logger, logging.ERROR, "publisher_close_failed", source=Source.THREADS,
                error_code="PUBLISH_FAILED",
            )


app = FastAPI(
    title="Threads Scraper Internal API", lifespan=_lifespan,
    docs_url=None, redoc_url=None, openapi_url=None,
)
app.include_router(router)
app.include_router(session_router)
