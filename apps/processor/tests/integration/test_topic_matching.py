"""MATCH_TOPICS against a real MongoDB: shared-item matching, retries and candidate isolation (v0.4 round 0b)."""

from __future__ import annotations

import os
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
from bson.binary import Binary
from trend_processor.config import EmbeddingSettings, Settings
from trend_processor.processing.embedding import identity_of, to_binary
from trend_processor.steps.base import StepContext
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.storage.mongo import connect, ensure_indexes
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    TOPICS,
    ensure_processing_indexes,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "min_cluster_size": 8, "min_samples": 2, "umap_neighbors": 15, "umap_components": 2, "seed": 42,
    "topic_match_threshold": 0.8, "topic_match_mode": "shared_items", "topic_match_min_overlap": 0.3,
    "topic_namespace": "series-a",
    "score": {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2},
    "detection": {"baseline_days": 1, "min_baseline_total": 10},
}
GOLD, STORM = np.array([1, 0, 0, 0], dtype=np.float32), np.array([0, 1, 0, 0], dtype=np.float32)


def item_ids(prefix: str, count: int) -> list[str]:
    """Return `count` content item IDs `prefix-<n>`."""

    return [f"{prefix}-{n}" for n in range(count)]


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class TopicMatchingIntegrationTests(unittest.TestCase):
    """Two runs of MATCH_TOPICS in shared_items mode with misleading centroids and foreign topics."""

    @classmethod
    def setUpClass(cls) -> None:
        """Use an isolated database."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_matching_it"),
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 4, 16))
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        cls.client.drop_database(cls.settings.mongo.database)
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)
        cls.identity_key = identity_of(cls.settings.embedding).key

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    def seed_run(self, run_id: str, evaluated_at: datetime, clusters: dict[int, tuple[list[str], np.ndarray]]) -> None:
        """Store the selected documents and clusters CLUSTER_DOCUMENTS would leave for a run."""

        documents, records = [], []
        for label, (items, centroid) in clusters.items():
            for item_id in items:
                documents.append({"run_id": run_id, "document_id": f"doc-{item_id}", "content_item_id": item_id, "source": "news",
                                  "published_at": evaluated_at - timedelta(hours=1), "evaluated_at": evaluated_at,
                                  "excluded_reason": None, "cluster_label": label})
            records.append({"run_id": run_id, "label": label, "centroid": Binary(to_binary(centroid)), "size": len(items),
                            "keywords": [{"term": f"term{label}", "weight": 1.0}], "sources": {"news": len(items)},
                            "representative_document_ids": [], "sample_document_ids": []})
        self.db[RUN_DOCUMENTS].insert_many(documents)
        self.db[RUN_CLUSTERS].insert_many(records)

    def match(self, run_id: str, evaluated_at: datetime) -> dict:
        """Run MATCH_TOPICS once and return its counters."""

        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(), "parameters": PARAMETERS})
        return MatchTopicsStep(self.settings)(job_input, StepContext(job_id=str(uuid.uuid4()), run_id=run_id)).counts

    def topic_of(self, run_id: str, item_id: str) -> str:
        """Return the topic a run assigned to an item."""

        return self.db[ASSIGNMENTS].find_one({"run_id": run_id, "content_item_id": item_id})["topic_id"]

    def test_items_decide_the_topic_and_retries_repeat_it(self) -> None:
        """Clusters follow their items, not their centroids; foreign and future topics never match; retries agree."""

        # Topics of another namespace and from the future, with centroids identical to this series' clusters.
        foreign = {"identity_key": self.identity_key, "last_seen_at": T, "centroid": Binary(to_binary(GOLD)), "last_run_id": "x"}
        self.db[TOPICS].insert_many([{**foreign, "_id": "other-series", "namespace": "series-b", "created_at": T - timedelta(days=1),
                                      "created_by_run_id": "x"},
                                     {**foreign, "_id": "from-the-future", "namespace": "series-a",
                                      "created_at": T + timedelta(days=2), "created_by_run_id": "y"}])
        gold, storm = item_ids("gold", 20), item_ids("storm", 20)
        self.seed_run("run-1", T, {0: (gold, GOLD), 1: (storm, STORM)})
        first = self.match("run-1", T)
        self.assertEqual((first["topics_created"], first["candidate_topics"]), (2, 0))
        gold_topic, storm_topic = self.topic_of("run-1", "gold-0"), self.topic_of("run-1", "storm-0")
        self.assertEqual(self.db[TOPICS].find_one({"_id": gold_topic})["namespace"], "series-a")

        # Six hours later the labels swap and the centroids point at the other topic.
        later = T + timedelta(hours=6)
        self.seed_run("run-2", later, {0: (storm[2:] + item_ids("new", 3), GOLD), 1: (gold + ["gold-20"], STORM)})
        second = self.match("run-2", later)
        self.assertEqual((second["topics_created"], second["topics_matched"], second["candidate_topics"]), (0, 2, 2))
        self.assertEqual((self.topic_of("run-2", "gold-0"), self.topic_of("run-2", "storm-5")), (gold_topic, storm_topic))
        stored = self.db[TOPICS].find_one({"_id": gold_topic})
        self.assertEqual((stored["last_run_id"], stored["previous_run_id"]), ("run-2", "run-1"))
        self.assertAlmostEqual(stored["last_similarity"], 20 / 21, places=5)

        # A retry of run-2 sees the topics as they were before it and repeats the same decisions.
        retry = self.match("run-2", later)
        self.assertEqual((retry["topics_created"], retry["topics_matched"]), (0, 2))
        self.assertEqual(self.topic_of("run-2", "gold-0"), gold_topic)
        self.assertEqual(self.db[TOPICS].find_one({"_id": gold_topic})["previous_run_id"], "run-1")


if __name__ == "__main__":
    unittest.main()
