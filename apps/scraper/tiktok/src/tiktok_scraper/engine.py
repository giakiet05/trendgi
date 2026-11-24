"""Select the Playwright-compatible driver that launches the scraper's Chromium.

Two drivers expose the same sync API: upstream Playwright and Patchright, a Playwright fork that
removes the automation signals Playwright leaves in the page (the ``--enable-automation`` switch,
``navigator.webdriver`` and the ``Runtime.enable`` CDP leak). Each driver raises its own exception
classes, so callers catch the tuples below instead of a single driver's ``Error``.
"""

from typing import Literal

import patchright.sync_api as patchright_api
import playwright.sync_api as playwright_api

BrowserEngine = Literal["playwright", "patchright"]
BROWSER_ENGINES: tuple[BrowserEngine, ...] = ("playwright", "patchright")

PlaywrightError = (playwright_api.Error, patchright_api.Error)
PlaywrightTimeoutError = (playwright_api.TimeoutError, patchright_api.TimeoutError)


def sync_playwright(engine: BrowserEngine = "playwright") -> playwright_api.PlaywrightContextManager:
    """Return the sync driver entry point of the configured engine.

    @param engine: ``playwright`` for the upstream driver, ``patchright`` for the patched fork.
    @returns: A context manager whose ``start()`` or ``with`` block yields a Playwright object.
    @raises ValueError: When the engine name is not supported.
    """

    if engine == "playwright":
        return playwright_api.sync_playwright()
    if engine == "patchright":
        return patchright_api.sync_playwright()
    raise ValueError(f"Unsupported TikTok browser engine: {engine}")
