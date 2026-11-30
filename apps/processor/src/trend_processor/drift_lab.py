"""Lab for closing trends whose story left their topic (plan v0.7 section 3.11 step 3, ADR-0027 part 2).

For every stored trend of a backtest series, measure at each later run how much of its topic still is the story
the trend opened on: the shared content items with the members at opening, the cosine between the mean member
embedding now and at opening, and the topic's scope. A replay of candidate closing rules then tells, per trend,
when it would have closed, so thresholds are chosen on labelled trends (should close: ECCO, Quán Nhà Haha; should
live: BIGBANG, Halloween, Olympia, iPhone Duo). Nothing is written to MongoDB.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

import numpy as np
from pymongo.database import Database

from trend_processor.processing.embedding import from_binary
from trend_processor.steps.evaluate_trends import analyses_before, is_container
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    EMBEDDINGS,
    TOPIC_ANALYSES,
    TOPICS,
    TRENDS,
)

GENERAL = "GENERAL"
# Vectors averaged into the corpus centre; raw cosines of mean embeddings sit near 0.99 for any two topics.
CENTRE_SAMPLE = 5000


# The `confident` container rule of plan v0.8 V8 (same defaults as DetectionParameters).
CONFIDENT_PROBABILITY = 0.7
CONFIDENT_STREAK = 2

@dataclass(frozen=True)
class StoryPoint:
    """How much of a trend's topic still is its opening story at one run.

    Attributes:
        trend_id: Trend.
        run_id: Run measured.
        evaluated_at: Evaluation time of the run.
        hours: Hours since the trend opened.
        members: Topic members (content items) at the run.
        item_share: Share of the members that were members at opening.
        story_cos: Cosine between the mean member embedding at the run and at opening; None without vectors.
        scope: Latest topic scope analyzed at or before the run, or None.
    """

    trend_id: str
    run_id: str
    evaluated_at: datetime
    hours: float
    members: int
    item_share: float
    story_cos: float | None
    scope: str | None


@dataclass(frozen=True)
class TrendStory:
    """One stored trend with its opening context and story points.

    Attributes:
        trend_id: Trend.
        title: Name of the topic at opening (`topic_at_open.name`), else the trend title.
        status: Stored final status.
        opened_at: Opening time.
        closed_at: When the stored trend ended or was dismissed, else None.
        scope_before_open: Topic scope analyzed before the opening run (`NEW` for a topic born at opening).
        points: Story points from the opening run on, in time order.
        expect: Label from the labels file (`close`, `live`), or None.
        container_confident: Whether the topic was a container before opening under the `confident` rule
            (plan v0.8 V8): GENERAL with probability >= 0.7, or two GENERAL analyses in a row.
    """

    trend_id: str
    title: str
    status: str
    opened_at: datetime
    closed_at: datetime | None
    scope_before_open: str | None
    points: tuple[StoryPoint, ...]
    expect: str | None = None
    container_confident: bool = False


def _mean_unit(vectors: Sequence[np.ndarray], centre: np.ndarray | None = None) -> np.ndarray | None:
    """Return the normalized mean of vectors minus the corpus centre, or None when there are none."""

    if not vectors:
        return None
    mean = np.mean(np.stack(vectors), axis=0) - (0 if centre is None else centre)
    norm = float(np.linalg.norm(mean))
    return mean / norm if norm else None


def _vectors(db: Database, identity_key: str | None, document_ids: Iterable[str]) -> list[np.ndarray]:
    """Load stored embeddings of documents for one embedding identity (missing vectors are skipped)."""

    if identity_key is None:
        return []
    ids = [f"{document_id}:{identity_key}" for document_id in document_ids]
    return [from_binary(bytes(row["vector"])) for row in db[EMBEDDINGS].find({"_id": {"$in": ids}}, projection={"vector": 1})]


def story_points(members_now: dict[str, str], members_open: dict[str, str], vectors_now: Sequence[np.ndarray],
                 open_centre: np.ndarray | None, corpus_centre: np.ndarray | None = None) -> tuple[float, float | None]:
    """Compare the members of a topic at one run with its members at the trend's opening.

    Args:
        members_now: Document ID to content item ID at the run.
        members_open: Document ID to content item ID at opening.
        vectors_now: Embeddings of the run's members.
        open_centre: Normalized centred mean embedding at opening, or None.
        corpus_centre: Mean embedding of the corpus subtracted before the cosine, or None.

    Returns:
        `(item_share, story_cos)`: share of the run's content items that were members at opening (0 when the run
        has no members), and the centred cosine of the mean embeddings (None when either side has no vectors).
    """

    items_now, items_open = set(members_now.values()), set(members_open.values())
    share = len(items_now & items_open) / len(items_now) if items_now else 0.0
    centre = _mean_unit(vectors_now, corpus_centre)
    cos = float(centre @ open_centre) if centre is not None and open_centre is not None else None
    return share, cos


def _members(db: Database, run_id: str, topic_id: str) -> dict[str, str]:
    """Return document ID to content item ID of a topic in one run."""

    return {row["document_id"]: row["content_item_id"] for row in db[ASSIGNMENTS].find(
        {"run_id": run_id, "topic_id": topic_id}, projection={"document_id": 1, "content_item_id": 1})}


def _scopes(db: Database, topic_id: str, namespace: str) -> list[tuple[datetime, str]]:
    """Return a topic's analyzed scopes in time order."""

    return [(row["evaluated_at"], row.get("scope")) for row in db[TOPIC_ANALYSES].find(
        {"topic_id": topic_id, "namespace": namespace}, projection={"evaluated_at": 1, "scope": 1}).sort("evaluated_at", 1)]


def _scope_at(scopes: Sequence[tuple[datetime, str]], at: datetime, *, strictly_before: bool = False) -> str | None:
    """Return the latest scope analyzed at (or strictly before) a time."""

    found = None
    for when, scope in scopes:
        if when < at or (when == at and not strictly_before):
            found = scope
    return found


def load_trend_stories(db: Database, series: str, labels: Sequence[dict] = ()) -> list[TrendStory]:
    """Measure every stored trend of a backtest series against the story it opened on.

    Args:
        db: Pipeline database (read only).
        series: Backtest series name; also the topic namespace of its trends.
        labels: Entries `{"match": substring of the opening title, "expect": "close" | "live"}`.

    Returns:
        Trend stories in opening order.

    Raises:
        ValueError: The series does not exist.
    """

    series_doc = db["backtest_series"].find_one({"name": series}, projection={"run_ids": 1})
    if series_doc is None:
        raise ValueError(f"no backtest series named {series}")
    runs = sorted(db["pipeline_runs"].find({"_id": {"$in": list(series_doc["run_ids"])}}, projection={"evaluated_at": 1}),
                  key=lambda run: run["evaluated_at"])
    stories: list[TrendStory] = []
    centres: dict[str, np.ndarray | None] = {}
    for trend in db[TRENDS].find({"namespace": series}).sort("created_at", 1):
        topic_id, opened_at = trend["topic_id"], trend["created_at"]
        title = (trend.get("topic_at_open") or {}).get("name") or trend.get("title") or trend["_id"]
        closed_at = trend.get("ended_at") if trend.get("status") in ("ENDED", "ARCHIVED") else (
            trend.get("updated_at") if trend.get("status") == "DISMISSED" else None)
        members_open = _members(db, trend["created_by_run_id"], topic_id)
        # The topic's own encoder: a document may hold vectors of several embedding profiles.
        topic = db[TOPICS].find_one({"_id": topic_id}, projection={"identity_key": 1})
        identity_key = topic.get("identity_key") if topic else None
        if identity_key is not None and identity_key not in centres:
            sample = [from_binary(bytes(row["vector"])) for row in db[EMBEDDINGS].find(
                {"identity_key": identity_key}, projection={"vector": 1}).limit(CENTRE_SAMPLE)]
            centres[identity_key] = np.mean(np.stack(sample), axis=0) if sample else None
        corpus_centre = centres.get(identity_key)
        open_centre = _mean_unit(_vectors(db, identity_key, members_open), corpus_centre)
        scopes = _scopes(db, topic_id, series)
        points = []
        for run in runs:
            at = run["evaluated_at"]
            if at < opened_at or (closed_at is not None and at > closed_at):
                continue
            members_now = _members(db, run["_id"], topic_id)
            if not members_now:
                continue
            share, cos = story_points(members_now, members_open, _vectors(db, identity_key, members_now), open_centre, corpus_centre)
            points.append(StoryPoint(trend["_id"], run["_id"], at, (at - opened_at).total_seconds() / 3600, len(set(members_now.values())),
                                     share, cos, _scope_at(scopes, at)))
        expect = next((label["expect"] for label in labels if label["match"].lower() in title.lower()), None)
        confident = is_container(analyses_before(db, topic_id, opened_at, CONFIDENT_STREAK), rule="confident",
                                 min_probability=CONFIDENT_PROBABILITY, min_streak=CONFIDENT_STREAK)
        stories.append(TrendStory(trend["_id"], title, trend.get("status", ""), opened_at, closed_at,
                                  _scope_at(scopes, opened_at, strictly_before=True) or "NEW", tuple(points), expect, confident))
    return stories


def drift_close_hours(story: TrendStory, *, min_cos: float | None, general_container: bool, confirm: int = 1,
                      container_rule: str = "latest") -> float | None:
    """Replay a `TOPIC_DRIFTED` rule on one trend and return the hours after opening when it would close.

    Args:
        story: Measured trend.
        min_cos: Close once `story_cos` stays below this for `confirm` consecutive runs; None skips the signal.
        general_container: Close at the first GENERAL scope after opening when the topic was already GENERAL
            before the trend opened (a container topic).
        confirm: Consecutive runs below `min_cos` needed to close.
        container_rule: `latest` (the newest analysis before opening was GENERAL) or `confident` (V8).

    Returns:
        Hours since opening of the closing run, or None when the rule never closes the trend.
    """

    below = 0
    for point in story.points:
        container = story.container_confident if container_rule == "confident" else story.scope_before_open == GENERAL
        if general_container and container and point.hours > 0 and point.scope == GENERAL:
            return point.hours
        if min_cos is not None and point.story_cos is not None and point.hours > 0:
            below = below + 1 if point.story_cos < min_cos else 0
            if below >= confirm:
                return point.hours
    return None
