"""Topic lifecycle (plan v0.7 section 3.1): ACTIVE, DORMANT or ARCHIVED from the last run that continued a topic.

Topics are never deleted (a deleted topic would come back under a new ID and break backtest history),
so topics that no cluster continues any more are marked instead and the dashboard hides them by default.
A topic a cluster continues again becomes ACTIVE again. The status is display state only: matching and
detection ignore it.
"""

from __future__ import annotations

from datetime import datetime, timedelta

ACTIVE, DORMANT, ARCHIVED = "ACTIVE", "DORMANT", "ARCHIVED"
# Four 6-hourly runs without a cluster make a topic DORMANT; seven more days make it ARCHIVED (plan Q1).
DORMANT_AFTER = timedelta(hours=24)
ARCHIVED_AFTER = DORMANT_AFTER + timedelta(days=7)


def topic_status(last_seen_at: datetime, evaluated_at: datetime) -> str:
    """Return the lifecycle status of a topic at evaluation time T.

    Args:
        last_seen_at: Evaluation time of the last run that continued the topic.
        evaluated_at: Evaluation time T.

    Returns:
        ACTIVE, DORMANT or ARCHIVED.
    """

    idle = evaluated_at - last_seen_at
    if idle < DORMANT_AFTER:
        return ACTIVE
    return DORMANT if idle < ARCHIVED_AFTER else ARCHIVED


def status_filters(evaluated_at: datetime) -> dict[str, dict]:
    """Return the `last_seen_at` condition of each status at T, for bulk updates.

    Topics seen after T are left out, so replaying a past T never rewrites the status of later topics.

    Args:
        evaluated_at: Evaluation time T.

    Returns:
        MongoDB `last_seen_at` condition per status.
    """

    dormant_from, archived_from = evaluated_at - DORMANT_AFTER, evaluated_at - ARCHIVED_AFTER
    return {
        ACTIVE: {"$gt": dormant_from, "$lte": evaluated_at},
        DORMANT: {"$gt": archived_from, "$lte": dormant_from},
        ARCHIVED: {"$lte": archived_from},
    }
