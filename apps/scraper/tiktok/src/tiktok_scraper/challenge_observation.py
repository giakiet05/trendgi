"""Explain an unidentified challenge without changing solver decisions or page state."""

import logging
from collections.abc import Sequence
from urllib.parse import urlsplit

from playwright.sync_api import Frame, Page
from trend_contracts import Source

_LAYOUT_OBSERVATION = """(body, selectors) => selectors.some(selector =>
    [...body.querySelectorAll(selector)].some(node => node.checkVisibility()))"""

# Describe the outermost visible challenge roots as a payload-free skeleton: tag names, sanitized
# class/id tokens, element sizes and image load state. Text, attributes, URLs and image data are
# never read, so the result cannot carry page content, credentials or tracking parameters.
_CHALLENGE_SKELETON = """(root) => {
  const token = value => String(value).replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40);
  const roots = [...root.querySelectorAll('[class*="captcha"], [id*="captcha"], iframe[src*="captcha"], iframe[src*="verify"]')]
    .filter(node => node.checkVisibility())
    .filter((node, index, all) => !all.some(other => other !== node && other.contains(node)))
    .slice(0, 3);
  let budget = 80;
  const describe = (node, depth) => {
    budget -= 1;
    const box = node.getBoundingClientRect();
    const entry = {tag: node.tagName.toLowerCase(), size: [Math.round(box.width), Math.round(box.height)]};
    const classes = [...node.classList].map(token).filter(Boolean).slice(0, 6);
    if (classes.length) entry.classes = classes;
    if (node.id) entry.id = token(node.id);
    if (node.tagName === 'IMG') { entry.complete = node.complete; entry.natural = [node.naturalWidth, node.naturalHeight]; }
    if (node.tagName === 'CANVAS') entry.natural = [node.width, node.height];
    if (node.getAttribute('draggable') === 'true') entry.draggable = true;
    if (!node.checkVisibility()) entry.hidden = true;
    const children = [...node.children].filter(child => !['SCRIPT', 'STYLE', 'svg'].includes(child.tagName));
    if (depth < 7 && budget > 0) {
      const described = children.slice(0, 8).map(child => budget > 0 ? describe(child, depth + 1) : null).filter(Boolean);
      if (described.length) entry.children = described;
    }
    if (children.length > 8) entry.more_children = children.length - 8;
    return entry;
  };
  return roots.map(node => describe(node, 0));
}"""
_SKELETON_TIMEOUT_MS = 1000
_MAX_FRAMES = 8


def _frame_host(frame: Frame) -> str | None:
    """Return only the hostname of a frame URL, never its path or query."""

    try:
        return (urlsplit(frame.url).hostname or "")[:80] or None
    except (ValueError, AttributeError):
        return None


def _skeleton(scope: Page | Frame) -> list | str:
    """Return the challenge skeleton of one scope, or the failure class name when it cannot be read."""

    try:
        result = scope.locator("html").evaluate(_CHALLENGE_SKELETON, timeout=_SKELETON_TIMEOUT_MS)
    except Exception as failure:
        # Only the class is retained: driver messages can contain page data or URLs.
        return type(failure).__name__[:80]
    return result if isinstance(result, list) else "InvalidObservation"


def log_unidentified_challenge(page: Page, identifiers: tuple[str, ...], frames: Sequence[Frame] = ()) -> None:
    """Log whether a later passive observation confirms absence or is unavailable.

    Args:
        page: Existing page where the normal detector returned no known layout.
        identifiers: Existing layout selectors, used only to explain that result.
        frames: Child frames that were also searched; their hosts and challenge skeletons are recorded.
    Returns:
        None. This observation never selects a solver or operates challenge controls.
    """

    diagnostic: dict[str, object] = {"operation": "observe_unidentified_challenge", "probe_status": "unavailable",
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
    diagnostic["page_skeleton"] = _skeleton(page)
    diagnostic["frame_count"] = len(frames)
    diagnostic["frames"] = [{"host": _frame_host(frame), "skeleton": _skeleton(frame)} for frame in list(frames)[:_MAX_FRAMES]]
    logging.getLogger("scraper.tiktok").warning(
        event, extra={"source": Source.TIKTOK, "error_code": code, "browser_diagnostic": diagnostic},
    )


def log_expired_challenge(text_matched: bool, rounds: int) -> None:
    """Log a challenge panel that ran out of time, apart from layouts the solver does not know.

    Args:
        text_matched: The panel said that it expired; False when it was only empty.
        rounds: Times this challenge was already opened again.
    """

    logging.getLogger("scraper.tiktok").warning("captcha_expired", extra={
        "source": Source.TIKTOK, "error_code": "CAPTCHA_EXPIRED", "attempt": rounds,
        "browser_diagnostic": {"operation": "observe_expired_challenge", "text_matched": text_matched}})
