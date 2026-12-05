"""Record allowlisted failure evidence without retaining exception text or source data."""

import logging
import math
import re
import time
import traceback
from contextlib import contextmanager
from contextvars import Context, ContextVar
from http.client import HTTPException
from pathlib import PurePath
from typing import Iterator
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit

from trend_contracts import Source

_context: ContextVar[dict | None] = ContextVar("scraper_diagnostic_context", default=None)
_REASONS = (
    ("target page, context or browser has been closed", "Target page, context or browser has been closed"),
    ("execution context was destroyed", "Execution context was destroyed"),
    ("cannot find context with specified id", "Cannot find context with specified id"),
    ("page crashed", "Page crashed"), ("browser has been closed", "Browser has been closed"),
    ("session closed", "Session closed"), ("connection closed", "Connection closed"),
    ("processsingleton", "Browser profile is already in use"),
    ("profile appears to be in use", "Browser profile is already in use"),
)
_METHODS = frozenset({"goto", "evaluate", "evaluate_all", "wait_for_timeout", "inner_text", "wait_for",
                      "set_default_timeout", "wheel", "move", "bring_to_front", "close", "json",
                      "wait_for_selector", "is_visible", "fill", "click", "launch", "launch_persistent_context", "new_page"})


def copy_diagnostic_context() -> Context:
    """Copy only diagnostic correlation into a worker, preserving existing poll-control boundaries.

    Returns:
        A fresh context containing no authentication data or cooperative poll-control state.
    """

    context = Context()
    context.run(_context.set, _context.get())
    return context


def safe_target(value: object) -> str | None:
    """Normalize a public target, stripping URL credentials, query and fragment.

    Args:
        value: Public handle, keyword identity or feed URL; never an exception message.
    Returns:
        A bounded printable identity, or None for invalid input.
    """

    if not isinstance(value, str):
        return None
    value = value.strip()
    if value.lower().startswith(("http://", "https://")):
        try:
            parsed = urlsplit(value)
            value = urlunsplit((parsed.scheme, parsed.hostname or "", parsed.path, "", ""))
        except ValueError:
            return None
    return "".join(char for char in value if char.isprintable())[:200] or None


def safe_message(error: Exception, *, unrecognized: str = "Unrecognized message withheld") -> tuple[str | None, str]:
    """Reconstruct only recognized driver clauses, excluding all arbitrary message text.

    Args:
        error: Original exception, which may contain credentials or page content.
        unrecognized: Fixed application-owned fallback text.
    Returns:
        Optional API operation and a fixed or normalized diagnostic reason.
    """

    message = str(error)
    first = message.splitlines()[0][:2000] if message else ""
    match = re.match(r"^(Page|Frame|Locator|Browser|BrowserContext|BrowserType|Mouse|Keyboard|Response|Request)\.([a-z_]+):", first)
    operation = f"{match[1]}.{match[2]}" if match and match[2] in _METHODS else None
    for needle, reason in _REASONS:
        if needle in first.lower():
            return operation, reason
    timeout = re.search(r"\bTimeout ([0-9]{1,9}(?:\.[0-9]{1,16})?)ms exceeded\b", first)
    if timeout:
        return operation, f"Timeout {timeout[1]}ms exceeded"
    network = re.search(r"\bnet::(ERR_[A-Z_]+)\b", first)
    if network and network[1] in {"ERR_TIMED_OUT", "ERR_CONNECTION_CLOSED", "ERR_CONNECTION_RESET",
                                  "ERR_NAME_NOT_RESOLVED", "ERR_HTTP_RESPONSE_CODE_FAILURE", "ERR_NETWORK_CHANGED"}:
        return operation, f"net::{network[1]}"
    return operation, unrecognized


def browser_state(page: object) -> dict:
    """Observe passive driver state; failures remain null instead of becoming false.

    Args:
        page: Existing browser page; no DOM, URL, cookies or headers are read.
    Returns:
        Nullable closed/connected flags and optional observation error class.
    """

    result = {"page_closed": None, "browser_connected": None}
    try:
        closed = page.is_closed()
        result["page_closed"] = closed if isinstance(closed, bool) else None
        browser = page.context.browser
        if browser is not None:
            connected = browser.is_connected()
            result["browser_connected"] = connected if isinstance(connected, bool) else None
    except Exception as error:
        result["probe_error_type"] = type(error).__name__[:80]
    return result


def safe_stack(error: Exception) -> list[dict]:
    """Return at most twelve file/function/line frames, excluding source, locals and paths."""

    frames = []
    for frame, line in list(traceback.walk_tb(error.__traceback__))[-12:]:
        filename, function = PurePath(frame.f_code.co_filename).name, frame.f_code.co_name
        frames.append({"file": filename if re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", filename) else "[redacted]",
                       "function": function if re.fullmatch(r"[A-Za-z0-9_<>]{1,80}", function) else "[redacted]", "line": line})
    return frames


def _number(value: object) -> float | None:
    """Return a finite nonnegative numeric observation, or None when unavailable."""

    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


def failure_category(error: Exception, code: str, stage: str, message: str) -> str:
    """Classify normalized codes and exception types without treating every failure as a crash."""

    if any(part in code for part in ("CHALLENGE", "CAPTCHA")):
        return "challenge"
    if code in {"SESSION_MISSING", "SESSION_EXPIRED"} or any(part in code for part in ("AUTH", "LOGIN", "API_KEY")):
        return "auth"
    if "SESSION_IN_USE" in code or "profile is already in use" in message:
        return "session_in_use"
    if "TIMEOUT" in code or isinstance(error, TimeoutError) or (isinstance(error, URLError) and isinstance(error.reason, TimeoutError)) or type(error).__name__ == "TimeoutError" or message.startswith("Timeout "):
        return "timeout"
    if "has been closed" in message or message in {"Session closed", "Connection closed"}:
        return "browser_closed"
    if message == "Page crashed":
        return "page_crashed"
    if isinstance(error, HTTPError) or "HTTP_" in code or code in {"API_FORBIDDEN", "RATE_LIMITED", "QUOTA_EXCEEDED"}:
        return "http"
    if "THROTTLED" in code:
        return "rate_limit"
    if isinstance(error, URLError | ConnectionError | HTTPException) or code == "MEDIA_DNS_FAILED" or message.startswith("net::"):
        return "network"
    if stage == "parse" or any(part in code for part in ("INVALID_API", "INVALID_VIDEO", "INVALID_RESULTS", "PARSE")):
        return "parse"
    return stage


def log_failure(error: Exception, *, source: str | None = None, stage: str | None = None,
                error_code: str | None = None, poll_id: str | None = None, target_id: str | None = None,
                page: object | None = None, started_at: float | None = None,
                timeout_seconds: float | None = None, http_status: int | None = None) -> None:
    """Emit structured original-error evidence to stdout and the existing run-log handler.

    Args:
        error: Original exception before wrapping or suppressing its cause.
        source, stage, error_code: Application-owned source, operation and stable code.
        poll_id, target_id: Known correlation identities, inherited from the current scope when absent.
        page: Optional existing browser page for passive driver state only.
        started_at, timeout_seconds, http_status: Observed timing, configured timeout and HTTP status.
    Returns:
        None. Arbitrary exception strings, source lines, locals and exception chains are omitted.
    """

    context = _context.get() or {}
    source = source or context.get("source")
    if source not in {item.value for item in Source}:
        return
    stage = stage or context.get("stage", "collection")
    stage = stage if stage in {"launch", "auth", "navigation", "collection", "parse", "media", "cleanup", "publish", "poll", "transcript", "discovery", "output"} else "collection"
    code = error_code or getattr(error, "code", None)
    code = code if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", code) else "UNCLASSIFIED"
    operation, message = safe_message(error)
    status = http_status if http_status is not None else error.code if isinstance(error, HTTPError) else None
    if status is None and (match := re.search(r"(?:^|_)HTTP_([1-5][0-9]{2})$", code)):
        status = int(match[1])
    status = status if isinstance(status, int) and not isinstance(status, bool) and 100 <= status <= 599 else None
    started_at = started_at if started_at is not None else context.get("started_at")
    elapsed = max(0, time.monotonic() - started_at) if _number(started_at) is not None else None
    timeout = _number(timeout_seconds if timeout_seconds is not None else context.get("timeout_seconds"))
    diagnostic = {"stage": stage, "category": failure_category(error, code, stage, message), "error_code": code,
                  "exception_type": type(error).__name__[:80], "driver_operation": operation,
                  "exception_message": message, "elapsed_seconds": round(elapsed, 4) if elapsed is not None else None,
                  "timeout_seconds": timeout, "http_status": status, "stack": safe_stack(error)}
    if page is not None:
        diagnostic["browser"] = browser_state(page)
    elif source in {"threads", "facebook", "tiktok"} and stage in {"launch", "auth", "navigation", "collection", "cleanup"}:
        diagnostic["browser"] = {"page_closed": None, "browser_connected": None}
    logging.getLogger(f"scraper.{source}").warning("scraper_failure_diagnostic", extra={
        "source": source, "poll_id": poll_id or context.get("poll_id"),
        "target_id": safe_target(target_id if target_id is not None else context.get("target_id")),
        "error_code": code, "failure_diagnostic": diagnostic,
    })


@contextmanager
def failure_scope(source: str | None, stage: str, *, poll_id: str | None = None, target_id: str | None = None,
                  page: object | None = None, timeout_seconds: float | None = None,
                  error_code: str | None = None) -> Iterator[None]:
    """Propagate correlation and log a raised failure without replacing it or retrying work.

    Args:
        source, stage: Application-owned source and operation labels.
        poll_id, target_id: Optional correlation overrides; absent values inherit the outer scope.
        page, timeout_seconds: Optional browser state and configured operation timeout.
        error_code: Optional diagnostic classification; never changes the raised exception.
    Yields:
        None; the wrapped operation retains its original result and exception.
    """

    context = (_context.get() or {}) | {"stage": stage, "started_at": time.monotonic()}
    context.update({key: value for key, value in {"source": source, "poll_id": poll_id,
                    "target_id": safe_target(target_id), "timeout_seconds": timeout_seconds}.items() if value is not None})
    token = _context.set(context)
    try:
        yield
    except Exception as error:
        if type(error).__name__ != "PollCancelled":
            log_failure(error, page=page, error_code=error_code)
        raise
    finally:
        _context.reset(token)
