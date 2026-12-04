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
from trend_processor.processing.embedding import from_binary, identity_of, to_binary
from trend_processor.processing.keywords import keyword_tokens_version
from trend_processor.steps.base import StepContext
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.storage.mongo import DOCUMENTS, connect, ensure_indexes
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    EMBEDDINGS,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    TOPICS,
    TRENDS,
    embedding_id,
    ensure_processing_indexes,
    selected_documents,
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

    def seed_texts(self, items: list[str], text: str, vector: np.ndarray) -> None:
        """Store the analysis text and vector of each item's document, as EMBED_DOCUMENTS would."""

        self.db[DOCUMENTS].insert_many([{"_id": f"doc-{item_id}", "content_item_id": item_id, "preprocessing_version": "v1",
                                         "analysis_text": text} for item_id in items])
        self.db[EMBEDDINGS].insert_many([{"_id": embedding_id(f"doc-{item_id}", self.identity_key), "document_id": f"doc-{item_id}",
                                          "vector": Binary(to_binary(vector))} for item_id in items])

    def match(self, run_id: str, evaluated_at: datetime, **overrides: object) -> dict:
        """Run MATCH_TOPICS once and return its counters."""

        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(),
                                             "parameters": {**PARAMETERS, **overrides}})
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

    def test_split_part_joins_and_status_follows_last_seen(self) -> None:
        """With joins on, a split part continues its topic; topics no cluster continues turn DORMANT then ARCHIVED."""

        join = {"topic_namespace": "series-join", "topic_join_min_overlap": 0.5, "topic_join_min_cos": 0.5}
        alike, other, third = (np.array(vector, dtype=np.float32) for vector in ([1, 0, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]))
        concert, film, lone = item_ids("concert", 30), item_ids("film", 10), item_ids("lone", 10)
        self.seed_run("join-1", T, {0: (concert, alike), 1: (film, other), 2: (lone, third)})
        self.match("join-1", T, **join)
        concert_topic, lone_topic = self.topic_of("join-1", "concert-0"), self.topic_of("join-1", "lone-0")

        later = T + timedelta(hours=6)
        part = np.array([1, 0.2, 0, 0], dtype=np.float32) / np.linalg.norm([1, 0.2])
        self.seed_run("join-2", later, {0: (concert[:18], alike), 1: (concert[18:], part), 2: (film, other)})
        counts = self.match("join-2", later, **join)
        self.assertEqual((counts["topics_created"], counts["topics_matched"], counts["topics_joined"]), (0, 2, 1))
        self.assertEqual({self.topic_of("join-2", "concert-0"), self.topic_of("join-2", "concert-29")}, {concert_topic})
        stored = self.db[TOPICS].find_one({"_id": concert_topic})
        self.assertEqual((stored["size"], stored["joined_clusters"], stored["sources"]), (30, 1, {"news": 30}))
        self.assertEqual(stored["lifecycle_status"], "ACTIVE")

        # The lone topic is not continued: DORMANT after a day, ARCHIVED after eight.
        self.seed_run("join-3", T + timedelta(days=2), {0: (concert, alike)})
        self.match("join-3", T + timedelta(days=2), **join)
        self.assertEqual(self.db[TOPICS].find_one({"_id": lone_topic})["lifecycle_status"], "DORMANT")
        self.seed_run("join-4", T + timedelta(days=9), {0: (concert, alike)})
        self.match("join-4", T + timedelta(days=9), **join)
        self.assertEqual(self.db[TOPICS].find_one({"_id": lone_topic})["lifecycle_status"], "ARCHIVED")
        self.assertEqual(self.db[TOPICS].find_one({"_id": concert_topic})["lifecycle_status"], "ACTIVE")

    def test_merge_guard_hands_items_back_to_both_topics(self) -> None:
        """A cluster merging two topics keeps both alive; a retry repeats the same split (v0.7 T5)."""

        guard = {"topic_namespace": "series-guard", "topic_guard_min_items": 10, "topic_guard_min_share": 0.3}
        labour_vec, laos_vec = (np.array(vector, dtype=np.float32) for vector in ([1, 0, 0, 0], [0, 1, 0, 0]))
        labour, laos, fresh = item_ids("labour", 30), item_ids("laos", 20), item_ids("fresh", 5)
        self.seed_run("guard-1", T, {0: (labour, labour_vec), 1: (laos, laos_vec)})
        self.match("guard-1", T, **guard)
        labour_topic, laos_topic = self.topic_of("guard-1", "labour-0"), self.topic_of("guard-1", "laos-0")

        later = T + timedelta(hours=6)
        # The merged cluster's keywords and centroid describe both topics; the guard recomputes them per topic.
        mixed = (labour_vec + laos_vec) / np.linalg.norm(labour_vec + laos_vec)
        self.seed_run("guard-2", later, {0: (labour + laos + fresh, mixed)})
        self.seed_texts(labour + fresh, "công nhân nhà máy giày lương thưởng tết", labour_vec)
        self.seed_texts(laos, "chủ tịch quốc hội lào thăm hữu nghị", laos_vec)
        for attempt in range(2):
            counts = self.match("guard-2", later, **guard)
            self.assertEqual((counts["clusters_guarded"], counts["topics_kept_by_guard"]), (1, 1), attempt)
            self.assertEqual({self.topic_of("guard-2", item) for item in laos}, {laos_topic})
            self.assertEqual({self.topic_of("guard-2", item) for item in labour + fresh}, {labour_topic})
            kept = self.db[TOPICS].find_one({"_id": laos_topic})
            self.assertEqual((kept["size"], kept["last_run_id"], kept["previous_run_id"]), (20, "guard-2", "guard-1"))
            continued = self.db[TOPICS].find_one({"_id": labour_topic})
            self.assertEqual(continued["size"], 35)
            labour_terms = [entry["term"] for entry in continued["keywords"]]
            laos_terms = [entry["term"] for entry in kept["keywords"]]
            self.assertTrue(labour_terms and laos_terms, attempt)
            self.assertFalse([term for term in labour_terms if "lào" in term], labour_terms)
            self.assertTrue([term for term in laos_terms if "lào" in term], laos_terms)
            self.assertNotIn("term0", continued["name"])
            np.testing.assert_allclose(from_binary(bytes(continued["centroid"])), labour_vec, atol=1e-6)
            np.testing.assert_allclose(from_binary(bytes(kept["centroid"])), laos_vec, atol=1e-6)

        # Without the guard the larger topic takes the whole cluster.
        self.seed_run("plain-1", T, {0: (labour, labour_vec), 1: (laos, laos_vec)})
        self.match("plain-1", T, topic_namespace="series-plain")
        self.seed_run("plain-2", later, {0: (labour + laos + fresh, labour_vec)})
        self.match("plain-2", later, topic_namespace="series-plain")
        self.assertEqual(len({self.topic_of("plain-2", item) for item in labour + laos}), 1)

    def test_trending_topic_reclaims_items_from_a_container(self) -> None:
        """A container swallowing an event with an open trend hands the event back below the share (plan v0.9 3.5)."""

        guard = {"topic_namespace": "series-trend-guard", "topic_guard_min_items": 30, "topic_guard_min_share": 0.3,
                 "topic_guard_trend_min_items": 10}
        traffic_vec, plane_vec = (np.array(vector, dtype=np.float32) for vector in ([1, 0, 0, 0], [0, 1, 0, 0]))
        traffic, plane = item_ids("traffic", 90), item_ids("plane", 20)
        self.seed_run("tguard-1", T, {0: (traffic, traffic_vec), 1: (plane, plane_vec)})
        self.match("tguard-1", T, **guard)
        traffic_topic, plane_topic = self.topic_of("tguard-1", "traffic-0"), self.topic_of("tguard-1", "plane-0")
        later = T + timedelta(hours=6)
        mixed = (3 * traffic_vec + plane_vec) / np.linalg.norm(3 * traffic_vec + plane_vec)
        self.seed_run("tguard-2", later, {0: (traffic + plane, mixed)})
        self.seed_texts(traffic, "tai nạn giao thông xe tải", traffic_vec)
        self.seed_texts(plane, "máy bay rơi learjet florida", plane_vec)

        # No open trend: 20 of 110 items (0.18) is below the share rule, so the container takes everything.
        self.match("tguard-2", later, **guard)
        self.assertEqual({self.topic_of("tguard-2", item) for item in plane}, {traffic_topic})

        self.db[TRENDS].insert_one({"_id": "trend-plane", "topic_id": plane_topic, "status": "CANDIDATE",
                                    "namespace": "series-trend-guard", "created_by_run_id": "tguard-1", "created_at": T})
        try:
            for attempt in range(2):
                counts = self.match("tguard-2", later, **guard)
                self.assertEqual(counts["clusters_guarded"], 1, attempt)
                self.assertEqual({self.topic_of("tguard-2", item) for item in plane}, {plane_topic}, attempt)
                self.assertEqual({self.topic_of("tguard-2", item) for item in traffic}, {traffic_topic}, attempt)
            # The rule off: the trend does not matter.
            self.match("tguard-2", later, **{**guard, "topic_guard_trend_min_items": 0})
            self.assertEqual({self.topic_of("tguard-2", item) for item in plane}, {traffic_topic})
        finally:
            self.db[TRENDS].delete_one({"_id": "trend-plane"})

    def test_selected_documents_load_only_current_keyword_tokens(self) -> None:
        """Tokens of the current version are loaded; stale or missing ones come back None (plan v0.7 3.12)."""

        self.seed_run("tokens-1", T, {0: (["tok-a", "tok-b", "tok-c"], GOLD)})
        self.db[DOCUMENTS].insert_many([
            {"_id": "doc-tok-a", "content_item_id": "tok-a", "preprocessing_version": "v1", "analysis_text": "giá vàng",
             "keyword_tokens": "| giá_vàng |", "keyword_version": keyword_tokens_version()},
            {"_id": "doc-tok-b", "content_item_id": "tok-b", "preprocessing_version": "v1", "analysis_text": "bão",
             "keyword_tokens": "| bão |", "keyword_version": "old"},
            {"_id": "doc-tok-c", "content_item_id": "tok-c", "preprocessing_version": "v1", "analysis_text": "tạng"},
        ])
        documents = {document.content_item_id: document for document in selected_documents(self.db, "tokens-1", kept_only=True)}
        self.assertEqual({item: document.keyword_tokens for item, document in documents.items()},
                         {"tok-a": "| giá_vàng |", "tok-b": None, "tok-c": None})
        self.assertEqual(documents["tok-b"].text, "bão")
        without_text = selected_documents(self.db, "tokens-1", kept_only=True, with_text=False)
        self.assertEqual({document.keyword_tokens for document in without_text}, {None})


if __name__ == "__main__":
    unittest.main()
