"""Rules of a topic's timeline (`topics.events`): how many developments one day may hold."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import timedelta, timezone

from trend_processor.processing.event_edits import EDITED

DISPLAY_TZ = timezone(timedelta(hours=7))
# Counted over every run that wrote the topic, not per run.
MAX_EVENTS_PER_DAY = 5
_YEARS = re.compile(r"(?<!\d)((?:19|20)\d{2})(?:\s*[/–-]\s*((?:19|20)\d{2}|\d{2})(?![\d/–-]))?(?!\d)")


def years_in(text: str) -> set[int]:
    """Return the years a text names; a season written `2026/27` or `2026-2027` names both of its years."""

    years = set()
    for first, second in _YEARS.findall(text):
        years.add(int(first))
        if len(second) == 4:
            years.add(int(second))
        elif second and int(second) == (int(first) + 1) % 100:
            # Anything else after the year is a month.
            years.add(int(first) + 1)
    return years


def event_day(event: Mapping) -> str:
    """Return the day of an event as YYYY-MM-DD; the day it was recorded (UTC+7) when it has none."""

    seen = event.get("first_seen_at")
    return event.get("date") or (seen.astimezone(DISPLAY_TZ).date().isoformat() if seen else "")


def free_places(kept: Sequence[Mapping], added: Sequence[Mapping], *, replace: bool) -> tuple[list[Mapping], list[Mapping]]:
    """Fit new events into the days of a timeline, turning points first.

    Args:
        kept: Events already recorded, oldest first. One marked `edited` carries a user's correction and is never pushed out.
        added: New events, in the order they were written.
        replace: Whether a turning point may push the oldest minor event out of a full day.

    Returns:
        The recorded events that stay and the new ones that got a place, both in their original order. A day that already
        held more than the limit keeps its events and only takes a turning point in exchange for a minor one.
    """

    stay, taken = list(kept), []
    held = Counter(event_day(event) for event in kept)
    for event in sorted(added, key=lambda entry: not entry.get("major")):
        day = event_day(event)
        if held[day] < MAX_EVENTS_PER_DAY:
            held[day] += 1
        elif replace and event.get("major") and (
                minor := next((old for old in stay if event_day(old) == day and not old.get("major") and not old.get(EDITED)), None)):
            stay = [old for old in stay if old is not minor]
        else:
            continue
        taken.append(event)
    return stay, [event for event in added if any(event is chosen for chosen in taken)]
