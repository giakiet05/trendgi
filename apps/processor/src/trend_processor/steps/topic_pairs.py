"""Topics that look like one another: which ones may be compared, and which pairs are close enough to ask about."""

from __future__ import annotations

from collections.abc import Sequence, Set
from datetime import datetime, timedelta

import numpy as np
from pymongo.database import Database

from trend_processor.processing.centering import center, mean_of_chunks
from trend_processor.processing.embedding import from_binary
from trend_processor.processing.manual import edited_by_user
from trend_processor.processing.review_rules import Pair, find_pairs
from trend_processor.steps.embed_documents import matrix_chunks
from trend_processor.storage.processing import TOPICS, selected_documents, vector_key
from trend_processor.storage.topic_checks import documents_held
from trend_processor.worker.schemas import ProcessingParameters


def named_topics(db: Database, evaluated_at: datetime, params: ProcessingParameters) -> list[dict]:
    """Load the topics that have an identity and got a cluster within the window, oldest first.

    Args:
        db: Processor database.
        evaluated_at: Evaluation time T.
        params: Processing parameters.

    Returns:
        Topic documents without their earlier state and analysis.
    """

    return list(db[TOPICS].find({"namespace": params.topic_namespace, "archived_model": {"$ne": True}, "matter": {"$ne": None}, "removed": None,
                                 "created_at": {"$lte": evaluated_at},
                                 "last_seen_at": {"$gte": evaluated_at - timedelta(hours=params.cluster_window_hours)}},
                                projection={"before": 0, "analysis": 0}).sort([("created_at", 1), ("_id", 1)]))


def live_topics(db: Database, evaluated_at: datetime, run_id: str, params: ProcessingParameters) -> list[dict]:
    """Load the topics of earlier runs that a machine may take down or merge, oldest first.

    Topics of this run have no identity until ANALYZE_TOPICS, a topic nobody edited is the only kind a machine may
    change, and a topic without a cluster for a whole window has no recent posts to judge.

    Args:
        db: Processor database.
        evaluated_at: Evaluation time T.
        run_id: Current run.
        params: Processing parameters.

    Returns:
        Topic documents without their earlier state and analysis.
    """

    return [row for row in named_topics(db, evaluated_at, params) if row.get("created_by_run_id") != run_id and not edited_by_user(row)]


def close_pairs(db: Database, topics: Sequence[dict], encoder_key: str, params: ProcessingParameters, evaluated_at: datetime, run_id: str,
                known_different: Set[frozenset[str]] = frozenset()) -> list[Pair]:
    """Find the pairs of topics alike enough to be one story, by their mean vectors or by the posts both held.

    Args:
        db: Processor database.
        topics: Topics, oldest first.
        encoder_key: Identity key of the encoder in use; topics of another encoder cannot be compared.
        params: Processing parameters.
        evaluated_at: Evaluation time T.
        run_id: Current run.
        known_different: Pairs the language model already called different.

    Returns:
        Pairs, most alike first; empty with fewer than two comparable topics or no document in the run.
    """

    comparable = [topic for topic in topics if topic["identity_key"] == encoder_key]
    documents = selected_documents(db, run_id, kept_only=True, with_text=False) if len(comparable) > 1 else []
    if not documents:
        return []
    mean = mean_of_chunks(matrix_chunks(db, documents, vector_key(encoder_key, params.compose_recipe)))
    centered, _ = center(np.stack([from_binary(bytes(topic["centroid"])) for topic in comparable]), mean)
    ids = [topic["_id"] for topic in comparable]
    held = documents_held(db, ids, run_id, evaluated_at - timedelta(hours=params.cluster_window_hours), evaluated_at)
    return find_pairs(ids, centered, held, known_different, params.review)
