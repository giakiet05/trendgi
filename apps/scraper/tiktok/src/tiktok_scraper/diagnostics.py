"""Record browser failures without retaining page content or arbitrary driver messages."""

import logging

from playwright.sync_api import Page
from scraper_shared.diagnostics import safe_message as _safe_message
from scraper_shared.diagnostics import safe_stack

from tiktok_scraper.browser import CHALLENGE_MARKERS
from tiktok_scraper.config import ScraperSettings

_STATE_SCRIPT = """(body, markers) => {
    const visible = selector => [...document.querySelectorAll(selector)].some(node => node.checkVisibility());
    const text = (body.innerText || '').toLowerCase();
    return {
        challenge_visible: markers.some(marker => text.includes(marker)) ||
            visible('iframe[src*="captcha"],iframe[src*="verify"],[id*="captcha"],[class*="captcha-verify"]'),
        auth_visible: location.pathname.startsWith('/login') || visible('input[type="password"]')
    };
}"""


def safe_message(error: Exception) -> tuple[str | None, str]:
    """Preserve TikTok's safe-message contract through the shared allowlist.

    Args:
        error: Original driver exception, potentially containing private payloads.
    Returns:
        Optional API operation and a reconstructed, payload-free reason.
    """

    return _safe_message(error, unrecognized="Browser operation failed; unrecognized message withheld")



def browser_state(page: Page) -> dict:
    """Read bounded browser/DOM state without navigating, solving a challenge or retaining content.

    Args:
        page: Existing page involved in the failure; it may already be closed.
    Returns:
        Nullable observations; a failed probe is explicitly marked unavailable.
    """

    state = {"page_closed": None, "context_page_count": None, "browser_connected": None,
             "challenge_visible": None, "auth_visible": None, "probe_status": "unavailable"}
    try:
        closed = page.is_closed()
        state["page_closed"] = closed if isinstance(closed, bool) else None
        context = page.context
        state["context_page_count"] = len(context.pages)
        browser = context.browser
        if browser is not None:
            connected = browser.is_connected()
            state["browser_connected"] = connected if isinstance(connected, bool) else None
        if closed is True:
            state["probe_status"] = "page_closed"
            return state
        evidence = page.locator("body").evaluate(_STATE_SCRIPT, CHALLENGE_MARKERS, timeout=250)
        if isinstance(evidence, dict) and all(isinstance(evidence.get(k), bool) for k in ("challenge_visible", "auth_visible")):
            state.update({k: evidence[k] for k in ("challenge_visible", "auth_visible")})
            state["probe_status"] = "observed"
    except Exception as failure:
        # Diagnostic failure must not replace the original collection error.
        state["probe_error_type"] = type(failure).__name__[:80]
    return state


def log_browser_failure(page: Page, settings: ScraperSettings, error: Exception, *,
                        operation: str, target: str, poll_id: str | None, response: dict,
                        profile: dict | None = None) -> None:
    """Log safe original-error metadata on the existing scraper and run-log handlers.

    Args:
        page: Existing failing page; no new browser/profile is created.
        settings: Validated driver settings used by this poll.
        error: Original exception before it is replaced by a safe public error.
        operation: Collector operation name.
        target: Existing public seed or keyword identity.
        poll_id: Correlation identity, or None outside API-managed polls.
        response: Allowlisted counters from TikTokItemCapture.summary().
        profile: Account state from ProfileObservation.diagnostic(), for a profile without videos.
    Returns:
        None. No raw exception message, traceback source or page payload is logged.
    """

    driver_operation, message = safe_message(error)
    module = type(error).__module__
    diagnostic = {"engine": settings.browser_engine, "channel": settings.browser_channel,
                  "operation": operation, "driver_operation": driver_operation,
                  "exception_type": type(error).__name__,
                  "exception_module": module if module.startswith(("playwright.", "patchright.", "tiktok_scraper.")) else "exception",
                  "exception_message": message, "stack": safe_stack(error),
                  "browser": browser_state(page), "response": response}
    if profile is not None:
        diagnostic["profile"] = profile
    logging.getLogger("scraper.tiktok").warning(
        "browser_failure_diagnostic", extra={"source": "tiktok", "poll_id": poll_id,
                                              "target_id": target, "browser_diagnostic": diagnostic})
