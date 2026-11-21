"""Input gate of Processing against a real MongoDB: short-text exclusion and the query relevance gate."""

from __future__ import annotations

import hashlib
import os
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np
from trend_processor.config import EmbeddingSettings, Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.processing.embedding import identity_of
from trend_processor.steps.base import StepContext
from trend_processor.steps.cluster_documents import ClusterDocumentsStep
from trend_processor.steps.embed_documents import EmbedDocumentsStep
from trend_processor.steps.filter_off_query import FilterOffQueryStep
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.storage.mongo import (
    DOCUMENTS,
    ITEMS,
    OBSERVATIONS,
    connect,
    ensure_indexes,
)
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    QUERY_EMBEDDINGS,
    RUN_DOCUMENTS,
    ensure_processing_indexes,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
CENTERS = {"vàng": 0, "bão": 1, "tạng": 2}
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "coverage_start": None, "min_cluster_size": 5, "min_samples": 2, "umap_neighbors": 5, "umap_components": 2,
    "seed": 42, "topic_match_threshold": 0.8, "query_relevance_min": 0.21,
    "score": {}, "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5,
                               "stable_observations": 3, "falling_windows_to_end": 2},
    # The 48-hour cluster window holds one seasonal day: compare with the same slot yesterday.
    "detection": {"baseline_days": 1},
}


class FakeEmbedder:
    """Keyword-aware vectors: texts sharing a keyword share a direction plus small text-seeded noise."""

    provider = "fake"

    def __init__(self, settings: EmbeddingSettings) -> None:
        """Remember identity and the texts encoded."""

        self.identity = identity_of(settings)
        self.texts: list[str] = []

    def encode(self, texts: list[str]) -> np.ndarray:
        """Return normalized float32 vectors."""

        self.texts.extend(texts)
        rows = []
        for text in texts:
            center = np.zeros(8, dtype=np.float32)
            center[next(index for word, index in CENTERS.items() if word in text)] = 1
            seed = int(hashlib.sha256(text.encode()).hexdigest()[:8], 16)
            vector = center + np.random.default_rng(seed).normal(0, 0.01, 8).astype(np.float32)
            rows.append(vector / np.linalg.norm(vector))
        return np.stack(rows)


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class QueryGateIntegrationTests(unittest.TestCase):
    """EMBED -> DISCOVER with the gate on, including a retry."""

    @classmethod
    def setUpClass(cls) -> None:
        """Seed seed-channel posts, on-query and off-query search results and one short post."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_query_gate_it"),
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 8, 16))
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        cls.client.drop_database(cls.settings.mongo.database)
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)
        cls.counter = 0
        cls.ids: dict[str, list[str]] = {}
        cls.seed("seed_gold", "vàng", 12, [("seed", None)])
        cls.seed("seed_storm", "bão", 12, [("seed", None)])
        cls.seed("on_query", "tạng", 12, [("expanded", "hiến tạng")])
        # Storm posts returned by the gold query: keyword search noise the gate must remove.
        cls.seed("off_query", "bão", 6, [("expanded", "giá vàng")])
        # Also published by a seed channel, so it is trusted whatever its score.
        cls.seed("seed_and_query", "bão", 1, [("seed", None), ("expanded", "giá vàng")])
        cls.seed("short", "vàng", 1, [("seed", None)], short=True)

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    @classmethod
    def seed(cls, group: str, word: str, count: int, found: list[tuple[str, str | None]], *, short: bool = False) -> None:
        """Insert documents, items and one observation per discovery path for a group of posts."""

        documents, observations, items = [], [], []
        for _ in range(count):
            cls.counter += 1
            item_id = str(uuid.UUID(int=cls.counter))
            cls.ids.setdefault(group, []).append(item_id)
            published_at = T - timedelta(hours=1 + cls.counter % 20)
            documents.append({"_id": f"doc-{cls.counter:04d}", "content_item_id": item_id, "preprocessing_version": PREPROCESSING_VERSION,
                              "source": "threads", "published_at": published_at, "collected_at": published_at,
                              "analysis_text": f"bài {word} số {cls.counter}", "flags": {"empty_text": False, "short_text": short}})
            for path, (scope, query) in enumerate(found):
                observations.append({"_id": f"obs-{cls.counter:04d}-{path}", "content_item_id": item_id, "source": "threads",
                                     "collected_at": (T - timedelta(days=1, minutes=path)).isoformat().replace("+00:00", "Z"),
                                     "author": {"external_id": None, "username": f"user-{cls.counter % 7}"},
                                     "discovery": {"scope": scope, "query": query},
                                     "kafka": {"topic": "raw-threads", "partition": 0, "offset": cls.counter * 10 + path}})
            items.append({"_id": item_id, "source": "threads", "external_id": item_id, "topic_membership": None})
        cls.db[DOCUMENTS].insert_many(documents)
        cls.db[OBSERVATIONS].insert_many(observations)
        cls.db[ITEMS].insert_many(items)

    def run_steps(self, run_id: str, embedders: list[FakeEmbedder]) -> dict:
        """Run SELECT_DOCUMENTS through MATCH_TOPICS and return their counts (filter, cluster, match merged as `topics`)."""

        def factory(settings: EmbeddingSettings) -> FakeEmbedder:
            embedder = FakeEmbedder(settings)
            embedders.append(embedder)
            return embedder

        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": T.isoformat(), "parameters": PARAMETERS})
        context = StepContext(job_id=str(uuid.uuid4()), run_id=run_id)
        SelectDocumentsStep(self.settings)(job_input, context)
        embed = EmbedDocumentsStep(self.settings, factory)(job_input, context).counts
        return {"embed": embed, "topics": {**FilterOffQueryStep(self.settings)(job_input, context).counts,
                                           **ClusterDocumentsStep(self.settings)(job_input, context).counts,
                                           **MatchTopicsStep(self.settings)(job_input, context).counts}}

    def membership(self, group: str) -> list[dict]:
        """Return the topic membership of every item of a group."""

        return [self.db[ITEMS].find_one({"_id": item_id})["topic_membership"] for item_id in self.ids[group]]

    def test_gate_removes_off_query_results(self) -> None:
        """Off-query search results and short posts never reach clustering; retries reuse query vectors."""

        run_id = "00000000-0000-4000-8000-0000000000aa"
        embedders: list[FakeEmbedder] = []
        # Emitting INFO records catches log `extra` keys that clash with LogRecord attributes.
        with self.assertLogs("trend_processor.steps", level="INFO") as logs:
            counts = self.run_steps(run_id, embedders)
        self.assertTrue(any("queries embedded" in line for line in logs.output))
        self.assertEqual(counts["embed"]["documents_eligible"], 43)
        self.assertEqual((counts["embed"]["queries"], counts["embed"]["query_embeddings_created"]), (2, 2))
        self.assertIn("giá vàng", embedders[0].texts)
        self.assertEqual((counts["topics"]["documents_off_query"], counts["topics"]["documents_clustered"]), (6, 37))
        self.assertEqual(self.db[QUERY_EMBEDDINGS].count_documents({}), 2)
        stored = self.db[RUN_DOCUMENTS].count_documents({"run_id": run_id, "excluded_reason": "off_query"})
        self.assertEqual(stored, 6)
        self.assertEqual(self.db[RUN_DOCUMENTS].count_documents({"run_id": run_id, "query_relevance": {"$ne": None}}),
                         counts["topics"]["documents_scored"])

        off_ids = set(self.ids["off_query"])
        assigned = {row["content_item_id"] for row in self.db[ASSIGNMENTS].find({"run_id": run_id})}
        self.assertFalse(assigned & off_ids)
        self.assertTrue(set(self.ids["on_query"]) & assigned)
        for membership in self.membership("off_query"):
            self.assertEqual((membership["topic_id"], membership["excluded_reason"], membership["run_id"]), (None, "off_query", run_id))
        trusted = self.membership("seed_and_query")[0]
        self.assertEqual(trusted["run_id"], run_id)
        self.assertNotIn("excluded_reason", trusted)
        self.assertIsNone(self.membership("short")[0])

        again = self.run_steps(run_id, embedders)
        self.assertEqual(again["embed"]["query_embeddings_created"], 0)
        self.assertEqual(again["topics"]["documents_off_query"], 6)
        self.assertEqual({row["content_item_id"] for row in self.db[ASSIGNMENTS].find({"run_id": run_id})}, assigned)


if __name__ == "__main__":
    unittest.main()
