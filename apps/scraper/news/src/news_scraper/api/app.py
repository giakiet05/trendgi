"""Compose the FastAPI application and manage process dependencies."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from scraper_shared.api.commands import runtime_defaults
from scraper_shared.kafka import KafkaConfig, KafkaPublisher, PublishError
from scraper_shared.logging import configure_logging
from trend_contracts import Source

from news_scraper.api.routes import ApiRuntime, router
from news_scraper.api.worker import PollManager
from news_scraper.config import load_settings
from news_scraper.ledger import ArticleLedger
from news_scraper.service import NewsScraperService


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Build process dependencies, start the worker, and close Kafka on shutdown."""

    logger = configure_logging(Source.NEWS)
    settings = load_settings()
    publisher = KafkaPublisher(
        KafkaConfig(
            bootstrap_servers=settings.kafka_bootstrap_servers,
            client_id=settings.kafka_client_id,
            delivery_timeout_seconds=settings.kafka_delivery_timeout_seconds,
        )
    )
    service = NewsScraperService(settings, {}, publisher, logger, ledger=ArticleLedger(settings.ledger_path))
    manager = PollManager(service, logger, source=Source.NEWS)
    await manager.start()
    application.state.runtime = ApiRuntime(manager, publisher, Source.NEWS, runtime_defaults=runtime_defaults(Source.NEWS, settings))
    try:
        yield
    finally:
        await manager.stop()
        try:
            await asyncio.to_thread(publisher.close)
        except PublishError as error:
            logger.error(
                "publisher_close_failed",
                exc_info=(type(error), error, error.__traceback__),
                extra={
                    "source": Source.NEWS,
                    "poll_id": None,
                    "target_id": None,
                    "error_code": type(error).__name__,
                    "item_count": None,
                },
            )


app = FastAPI(
    title="News Scraper Internal API",
    lifespan=_lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

app.include_router(router)
