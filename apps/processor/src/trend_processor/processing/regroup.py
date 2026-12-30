"""Cluster again what the first pass left over: outliers and clusters dropped as not one story.

Reducing a whole window to a few dimensions presses small stories into their crowded field. Without the large topics
around them the same posts separate better, so the leftovers are centred and reduced again from their original vectors.
Topics found by the first pass are never touched.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone

import numpy as np

from trend_processor.processing.clustering import ClusteringResult, cluster_documents
from trend_processor.processing.matching import Proposal
from trend_processor.storage.processing import EligibleDocument
from trend_processor.worker.schemas import (
    MatchingParameters,
    ProcessingParameters,
    TrendParameters,
)

HEAT_WINDOW = timedelta(hours=24)


def cluster_leftovers(embeddings: np.ndarray, params: ProcessingParameters,
                      restore: Callable[[np.ndarray], None] | None = None) -> ClusteringResult:
    """Cluster the leftover posts of a run with a smaller minimum size.

    Args:
        embeddings: Stored unit vectors of the leftover posts `(n, d)`, in a fixed order.
        params: Run parameters; only the cluster size changes and the burst pass stays off.
        restore: Writes the original vectors back, see `cluster_documents`.

    Returns:
        Clusters over the leftover posts; none when there are too few posts.
    """

    smaller = params.model_copy(update={"min_cluster_size": params.matching.regroup_min_cluster_size, "burst_mode": "off"})
    return cluster_documents(embeddings, smaller, restore=restore)


def is_hot(documents: Sequence[EligibleDocument], evaluated_at: datetime, trend: TrendParameters) -> bool:
    """Tell whether the last 24 hours of a cluster alone could open a trend.

    Args:
        documents: Members of the cluster.
        evaluated_at: Evaluation time T.
        trend: Trend rules (`open_min_posts`, `open_min_channels`, `open_min_sources`).

    Returns:
        True when posts, channels and sources all reach the opening numbers.
    """

    start = evaluated_at - HEAT_WINDOW
    # MongoDB returns naive UTC datetimes.
    recent = [entry for entry in documents if start < (entry.published_at if entry.published_at.tzinfo else
                                                       entry.published_at.replace(tzinfo=timezone.utc)) <= evaluated_at]
    return (len(recent) >= trend.open_min_posts and len({entry.channel for entry in recent if entry.channel}) >= trend.open_min_channels
            and len({entry.source for entry in recent}) >= trend.open_min_sources)


def worth_asking(documents: Sequence[EligibleDocument], proposals: Sequence[Proposal], evaluated_at: datetime,
                 matching: MatchingParameters, trend: TrendParameters) -> bool:
    """Tell whether a leftover cluster deserves a language model call.

    A large window leaves hundreds of small clusters, and most could not open a trend whatever the answer is. Those that
    hold a good part of a known topic are asked too, otherwise a topic found here would lose its cluster as it cools down.

    Args:
        documents: Members of the cluster.
        proposals: Existing topics near the cluster.
        evaluated_at: Evaluation time T.
        matching: Matching rules (`min_topic_share`).
        trend: Trend rules.

    Returns:
        True when the cluster should be judged.
    """

    return (any(entry.shared and entry.topic_share >= matching.min_topic_share for entry in proposals)
            or is_hot(documents, evaluated_at, trend))
