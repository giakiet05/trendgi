"""Human decisions on topics and trends that the pipeline must respect (v0.4 round 3, plan section 3.7).

The server stores the decisions; runs read them:

- `topics.hidden`: a user hid the topic (spam, duplicate, out of scope); its open trend ends and the LLM skips it.
- `topics.name_override`, `topics.domain_override`: a user edited the topic; runs never take it down or merge it.
- `topics.event_edits`: a user corrected or deleted developments; runs read the corrected timeline and leave the topic alone.
- `topics.review_locked`: a user undid a take-down or a merge; runs never repeat it.
- `topics.trend_blocked_until`: a user dismissed a trend of the topic; no new trend opens before that time.
- `trends.dismissed_by == "USER"`: a user dismissed the trend; runs never overwrite it.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

USER = "USER"
# Topic fields only a user sets.
EDIT_FIELDS = ("hidden", "name_override", "domain_override", "event_edits", "review_locked", "trend_blocked_until")


def may_open(topic: Mapping, evaluated_at: datetime) -> bool:
    """Return whether human decisions allow a new trend on a topic at T.

    Args:
        topic: Topic document.
        evaluated_at: Evaluation time T; a block ends when T reaches `trend_blocked_until`.

    Returns:
        False for a hidden or taken-down topic or one whose trend a user dismissed recently.
    """

    blocked_until = topic.get("trend_blocked_until")
    if blocked_until is not None and blocked_until.tzinfo is None:
        blocked_until = blocked_until.replace(tzinfo=timezone.utc)
    return not topic.get("hidden") and not topic.get("removed") and (blocked_until is None or evaluated_at >= blocked_until)


def edited_by_user(topic: Mapping) -> bool:
    """Return whether a user decided anything about the topic, which keeps REVIEW_TOPICS away from it."""

    return any(topic.get(field) for field in EDIT_FIELDS)


def dismissed_by_user(trend: Mapping | None) -> bool:
    """Return whether a user dismissed the trend; runs must leave such trends untouched."""

    return bool(trend) and trend.get("dismissed_by") == USER


REANALYZE_FIELD = "reanalyze_requested_at"
"""Set by the server when a user asks for a fresh LLM analysis (v0.5 round 4)."""


def reanalysis_requested(document: Mapping | None) -> bool:
    """Return True when a user asked to analyze this topic again.

    Args:
        document: Topic document, or None.

    Returns:
        Whether the request flag is set; the next analysis skips the reuse check.
    """

    return bool(document and document.get(REANALYZE_FIELD))


def clear_reanalysis(collection, document: Mapping) -> None:
    """Clear the request that was read, leaving a newer request made during the run in place.

    Args:
        collection: Topics collection.
        document: The document as read before analysis.
    """

    requested = document.get(REANALYZE_FIELD)
    if requested:
        collection.update_one({"_id": document["_id"], REANALYZE_FIELD: requested}, {"$unset": {REANALYZE_FIELD: ""}})
