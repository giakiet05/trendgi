"""Human decisions on topics and trends that the pipeline must respect (v0.4 round 3, plan section 3.7).

The server stores the decisions; runs read them:

- `topics.hidden`: a user hid the topic (spam, duplicate, out of scope).
- `topics.category_override`: a user set the category (EVENT, GENERAL, NOISE), which wins over the LLM.
- `topics.trend_blocked_until`: a user dismissed a trend of the topic; no new trend opens before that time.
- `trends.dismissed_by == "USER"`: a user dismissed the trend; runs never overwrite it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone

USER = "USER"
SCOPES = frozenset({"EVENT", "GENERAL"})


@dataclass(frozen=True)
class ManualGate:
    """What human decisions allow for one topic at T.

    Attributes:
        suppressed: The topic is hidden or a user set it to NOISE: no trend opens, open trends are dismissed and
            the LLM does not analyze it again.
        scope_override: EVENT or GENERAL set by a user, used instead of the LLM scope; None to follow the LLM.
        blocked: A user dismissed one of its trends recently: no new trend opens yet.
    """

    suppressed: bool = False
    scope_override: str | None = None
    blocked: bool = False

    @property
    def may_open(self) -> bool:
        """Return whether a new trend may open for the topic."""

        return not self.suppressed and not self.blocked


def manual_gate(topic: Mapping | None, evaluated_at: datetime) -> ManualGate:
    """Read the human decisions stored on a topic document.

    Args:
        topic: Topic document, possibly without any of the fields (topics written before round 3).
        evaluated_at: Evaluation time T; a block ends when T reaches `trend_blocked_until`.

    Returns:
        The gate; an empty gate when the topic carries no decision.
    """

    if not topic:
        return ManualGate()
    category = (topic.get("category_override") or {}).get("value")
    blocked_until = topic.get("trend_blocked_until")
    if blocked_until is not None and blocked_until.tzinfo is None:
        blocked_until = blocked_until.replace(tzinfo=timezone.utc)
    return ManualGate(suppressed=bool(topic.get("hidden")) or category == "NOISE",
                      scope_override=category if category in SCOPES else None,
                      blocked=blocked_until is not None and evaluated_at < blocked_until)


def dismissed_by_user(trend: Mapping | None) -> bool:
    """Return whether a user dismissed the trend; runs must leave such trends untouched."""

    return bool(trend) and trend.get("dismissed_by") == USER


REANALYZE_FIELD = "reanalyze_requested_at"
"""Set by the server when a user asks for a fresh LLM analysis (v0.5 round 4)."""


def reanalysis_requested(document: Mapping | None) -> bool:
    """Return True when a user asked to analyze this topic or trend again.

    Args:
        document: Topic or trend document, or None.

    Returns:
        Whether the request flag is set; the next analysis skips the reuse check.
    """

    return bool(document and document.get(REANALYZE_FIELD))


def clear_reanalysis(collection, document: Mapping) -> None:
    """Clear the request that was read, leaving a newer request made during the run in place.

    Args:
        collection: Topics or trends collection.
        document: The document as read before analysis.
    """

    requested = document.get(REANALYZE_FIELD)
    if requested:
        collection.update_one({"_id": document["_id"], REANALYZE_FIELD: requested}, {"$unset": {REANALYZE_FIELD: ""}})
