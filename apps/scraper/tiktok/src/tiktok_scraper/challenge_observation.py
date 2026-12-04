"""Explain an unidentified challenge without changing solver decisions or page state."""

import logging

from playwright.sync_api import Page
from trend_contracts import Source

_LAYOUT_OBSERVATION = """(body, selectors) => selectors.some(selector =>
    [...body.querySelectorAll(selector)].some(node => node.checkVisibility()))"""


def log_unidentified_challenge(page: Page, identifiers: tuple[str, ...]) -> None:
    """Log whether a later passive observation confirms absence or is unavailable.

    Args:
        page: Existing page where the normal detector returned no known layout.
        identifiers: Existing layout selectors, used only to explain that result.
    Returns:
        None. This observation never selects a solver or operates challenge controls.
    """

    diagnostic = {"operation": "observe_unidentified_challenge", "probe_status": "unavailable",
                  "known_layout_visible": None}
    event, code = "captcha_layout_observation_unavailable", "CAPTCHA_DOM_UNAVAILABLE"
    try:
        observed = page.locator("body").evaluate(_LAYOUT_OBSERVATION, identifiers, timeout=250)
        if isinstance(observed, bool):
            diagnostic.update(probe_status="observed", known_layout_visible=observed)
            # A later observation is not evidence that the earlier probe succeeded.
            event, code = (("captcha_layout_observation_changed", "CAPTCHA_LAYOUT_OBSERVATION_CHANGED")
                           if observed else ("captcha_layout_unknown", "CAPTCHA_LAYOUT_UNKNOWN"))
        else:
            diagnostic["exception_type"] = "InvalidObservation"
    except Exception as failure:
        # Only the class is retained: driver messages can contain page data or URLs.
        diagnostic["exception_type"] = type(failure).__name__[:80]
    logging.getLogger("scraper.tiktok").warning(
        event, extra={"source": Source.TIKTOK, "error_code": code, "browser_diagnostic": diagnostic},
    )
