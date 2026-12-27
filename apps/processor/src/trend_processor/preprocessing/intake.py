"""Decide which valid observations are not worth storing (STORE_OBSERVATIONS).

These records are well-formed, unlike a `Rejection`; they are counted apart so that a crawl full of old posts does not
look like a broken scraper, and a jump of `missing_time` does.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta

from trend_processor.preprocessing.cleaning import BOT_AUTHORS, channel_key, is_reply
from trend_processor.preprocessing.selection import clamp_published_at, parse_utc

MISSING_TIME, TOO_OLD, BOT, REPLY = "missing_time", "too_old", "bot", "reply"
SKIP_REASONS = (MISSING_TIME, TOO_OLD, BOT, REPLY)


def skip_reason(observation: Mapping, max_age: timedelta) -> str | None:
    """Return why an observation is dropped, or None when it is stored.

    Age is measured at crawl time rather than now, so retrying a run drops exactly the same records. A post without a
    publish time is dropped instead of borrowing the crawl time, which would turn old posts into new ones.

    Args:
        observation: Observation document built from a valid raw event.
        max_age: Analysis window of the run.

    Returns:
        One of `SKIP_REASONS`, or None.
    """

    if not observation.get("published_at"):
        return MISSING_TIME
    collected = parse_utc(observation["collected_at"])
    published = clamp_published_at(parse_utc(observation["published_at"]), collected, source=observation["source"], url=observation["url"])
    if collected - published > max_age:
        return TOO_OLD
    if channel_key(observation["source"], observation.get("author")) in BOT_AUTHORS:
        return BOT
    if is_reply(observation["source"], (observation["content"].get("text") or "").strip()):
        return REPLY
    return None
