"""A user's edits of a topic's timeline (`topics.event_edits`), applied on top of `topics.events` (ADR-0059).

The server alone writes the edits, because a run rewrites the whole `events` array. The server has the same rule in
`internal/storyevents`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

EVENT_EDITS = "event_edits"
# Set in memory on an event that carries a user's values, so a new event cannot push it out of its day.
EDITED = "edited"


def _by_event(edits: Sequence[Mapping]) -> dict[tuple[str, str], Mapping]:
    """Index edits by the run that recorded the event and its recorded text, the only things that name an event."""

    return {(edit["first_seen_run_id"], edit["original_text"]): edit for edit in edits}


def view_events(events: Sequence[Mapping], edits: Sequence[Mapping] | None) -> list[dict | None]:
    """Return what readers see of every event.

    Args:
        events: Recorded events.
        edits: Edits of the topic, or None.

    Returns:
        One entry per event, in order: its fields with the user's values, or None when the user deleted it.
    """

    by_event, views = _by_event(edits or []), []
    for event in events:
        edit = by_event.get((event.get("first_seen_run_id"), event.get("text")))
        if edit is None:
            views.append(dict(event))
        elif edit.get("deleted"):
            views.append(None)
        else:
            views.append({**event, "date": edit["date"], "text": edit["text"], "major": edit["major"], EDITED: True})
    return views


def shown_events(topic: Mapping) -> list[dict]:
    """Return the events of a topic as readers see them: edited ones with the user's values, deleted ones left out."""

    return [view for view in view_events(topic.get("events") or [], topic.get(EVENT_EDITS)) if view is not None]


def withdrawn_events(topic: Mapping) -> list[dict]:
    """Return the recorded versions (`date`, `text`) a user corrected or deleted.

    The event check needs them to refuse the same claim when the writer makes it again; the writer must never see them.
    """

    return [{"date": edit.get("original_date"), "text": edit["original_text"]} for edit in topic.get(EVENT_EDITS) or []]
