"""Reuse shared private command, status, health, and readiness routes."""

from scraper_shared.api.routes import ApiRuntime, router

__all__ = ["ApiRuntime", "router"]
