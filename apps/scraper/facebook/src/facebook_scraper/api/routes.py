"""Expose the shared command and probe routes for the Facebook API."""

from scraper_shared.api.routes import ApiRuntime, router

__all__ = ["ApiRuntime", "router"]
