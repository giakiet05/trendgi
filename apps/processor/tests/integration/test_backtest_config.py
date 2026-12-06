"""Backtest controls against an isolated MongoDB, with no encoder or LLM calls."""

from __future__ import annotations

import os
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from trend_processor.config import Settings
from trend_processor.preprocessing.compose import PREPROCESSING_VERSION
from trend_processor.steps.base import StepContext
from trend_processor.steps.evaluate_trends import EvaluateTrendsStep
from trend_processor.steps.select_documents import SelectDocumentsStep
from trend_processor.storage.mongo import DOCUMENTS, OBSERVATIONS, connect
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPIC_ANALYSES,
    TOPIC_OBSERVATIONS,
    TOPICS,
    TRENDS,
    population_collection_start,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "coverage_start": (T - timedelta(days=10)).isoformat(), "min_cluster_size": 5, "min_samples": 2,
    "umap_neighbors": 5, "umap_components": 2, "seed": 42, "topic_match_threshold": 0.8,
    "score": {}, "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5,
                                "stable_observations": 3, "falling_windows_to_end": 2},
    "detection": {"baseline_days": 1, "min_baseline_total": 1, "min_items": 1, "min_channels": 1, "z_threshold": 2},
}


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs isolated MongoDB")
class BacktestConfigIntegrationTests(unittest.TestCase):
    """Selection and detection use one filtered population and honor explicit manual controls."""

    def setUp(self) -> None:
        """Create a unique empty test database, closed and dropped only by this test."""

        base = Settings.from_env()
        self.settings = replace(base, mongo=replace(base.mongo, database="processor_backtest_" + uuid4().hex))
        self.client = connect(self.settings.mongo)
        self.db = self.client[self.settings.mongo.database]

    def tearDown(self) -> None:
        """Remove only the unique fixture database and close its client."""

        self.client.drop_database(self.settings.mongo.database)
        self.client.close()

    def add(self, key: str, *, source: str = "news", scopes: tuple[str, ...] = ("seed",),
            observed: datetime | None = None, hours: int = 1) -> str:
        """Insert one eligible document with explicit discovery evidence; return its document ID."""

        text = "Giá vàng trong nước tăng mạnh trong phiên giao dịch sáng nay khi thị trường thế giới có nhiều biến động."
        self.db[DOCUMENTS].insert_one({"_id": key, "content_item_id": key, "preprocessing_version": PREPROCESSING_VERSION,
                                      "source": source, "channel": f"{source}:{key}", "published_at": T - timedelta(hours=hours),
                                      "analysis_text": text, "flags": {},
                                      "parts": {"title": text, "text": text, "transcript": None, "ocr": None,
                                                "hashtags": [], "sources": {"title": key}}})
        for index, scope in enumerate(scopes):
            self.db[OBSERVATIONS].insert_one({"_id": f"{key}:{index}", "content_item_id": key, "source": source,
                                             "collected_at": (observed or T - timedelta(days=2)).isoformat(),
                                             "author": {"external_id": key}, "discovery": {"scope": scope}, "metrics": None})
        return key

    def select(self, run_id: str, **overrides: object) -> tuple[JobInput, dict]:
        """Run the real selection step with overrides and return input plus observed counters."""

        job = JobInput(kind="EVALUATE", evaluated_at=T, parameters={**PARAMETERS, **overrides})
        result = SelectDocumentsStep(self.settings)(job, StepContext(job_id=run_id, run_id=run_id))
        return job, result.counts

    def test_source_seed_filters_for_both_recipes(self) -> None:
        """Mixed and backfilled seed evidence pass; expanded or missing evidence fail in both routes."""

        self.add("seed")
        self.add("mixed", scopes=("expanded", "seed"))
        self.add("expanded", scopes=("expanded",))
        self.add("missing", scopes=())
        self.add("future", observed=T + timedelta(seconds=1))
        self.add("facebook", source="facebook")
        self.add("old-coverage", hours=200, observed=T - timedelta(days=20))
        for recipe in (None, "v3-notx"):
            run_id = str(uuid4())
            _, counts = self.select(run_id, data_sources=["news"], discovery_scope="seed_only", compose_recipe=recipe)
            with self.subTest(recipe=recipe):
                self.assertEqual(set(self.db[RUN_DOCUMENTS].distinct("content_item_id", {"run_id": run_id})), {"seed", "mixed", "future"})
                self.assertEqual(counts["documents_selected"], 3)
                self.assertEqual(counts["documents_excluded_source"], 1)
                self.assertEqual(counts["documents_excluded_discovery"], 2)
        self.assertEqual(population_collection_start(self.db, sources=["news"], seed_only=True), T - timedelta(days=20))

    def test_source_share_cap_for_both_recipes(self) -> None:
        """A dominant source is cut to the share, the same items are kept by both recipes, and None keeps all."""

        for index in range(30):
            self.add(f"news-{index}")
        for index in range(10):
            self.add(f"tiktok-{index}", source="tiktok")
        kept_by_recipe = {}
        for recipe in (None, "v3-notx"):
            run_id = str(uuid4())
            _, counts = self.select(run_id, compose_recipe=recipe, source_max_share=0.5)
            kept = set(self.db[RUN_DOCUMENTS].distinct("content_item_id", {"run_id": run_id}))
            with self.subTest(recipe=recipe):
                self.assertEqual(counts["documents_selected"], 20)
                self.assertEqual(counts["documents_capped_news"], 20)
                self.assertNotIn("documents_capped_tiktok", counts)
                self.assertEqual(sum(item.startswith("news-") for item in kept), 10)
            kept_by_recipe[recipe] = kept
        self.assertEqual(kept_by_recipe[None], kept_by_recipe["v3-notx"])
        run_id = str(uuid4())
        _, counts = self.select(run_id)
        self.assertEqual(counts["documents_selected"], 40)
        self.assertFalse(any(name.startswith("documents_capped_") for name in counts))

    def test_detection_uses_filtered_totals_and_ignores_stale_llm(self) -> None:
        """Excluded source volume cannot distort baseline share; none ignores stale scope/flag/history."""

        topic_docs = []
        for index in range(20):
            hours = 1 if index < 10 else 25
            key = self.add(f"news-{index}", hours=hours)
            if index < 8 or 10 <= index < 12:
                topic_docs.append(key)
        for index in range(30):
            self.add(f"other-{index}", source="tiktok")
        self.db[TOPICS].insert_one({"_id": "gold", "name": "gold", "last_seen_at": T,
                                   "analysis": {"scope": "GENERAL", "flagged": True, "name": "stale LLM name"}})
        self.db[TOPIC_ANALYSES].insert_one({"topic_id": "gold", "evaluated_at": T - timedelta(hours=2),
                                          "scope": "GENERAL", "scope_probabilities": {"GENERAL": 1.0}})
        run_id = str(uuid4())
        job, _ = self.select(run_id, analysis_mode="none", data_sources=["news"], discovery_scope="seed_only")
        self.db[ASSIGNMENTS].insert_many([{"run_id": run_id, "topic_id": "gold", "document_id": key,
                                           "content_item_id": key, "source": "news", "published_at": T - timedelta(hours=1 if key in topic_docs[:8] else 25)}
                                          for key in topic_docs])
        EvaluateTrendsStep(self.settings)(job, StepContext(job_id=run_id, run_id=run_id))
        observation = self.db[TOPIC_OBSERVATIONS].find_one({"run_id": run_id})
        self.assertEqual(observation["detection"]["decision"], "TRUE")
        self.assertAlmostEqual(observation["detection"]["expected"], 2.0)
        self.assertEqual(observation["sources"], {"news": 8})
        trend = self.db[TRENDS].find_one({"created_by_run_id": run_id})
        self.assertIsNotNone(trend)
        self.assertIsNone(trend["scope_before_open"])
        self.assertFalse(trend["container_at_open"])
        self.assertIsNone(trend["topic_at_open"]["scope"])
        self.assertIsNone(trend["topic_at_open"]["summary"])
        self.assertEqual(self.db[TOPICS].find_one({"_id": "gold"})["analysis"]["scope"], "GENERAL")
        # Explicit user NOISE must still suppress the topic with analysis disabled.
        self.db[TOPICS].update_one({"_id": "gold"}, {"$set": {"category_override": {"value": "NOISE"}}})
        result = EvaluateTrendsStep(self.settings)(job, StepContext(job_id=run_id, run_id=run_id))
        latest = self.db[TOPIC_OBSERVATIONS].find_one({"run_id": run_id})
        self.assertEqual(result.counts["topics_suppressed_manual"], 1)
        self.assertIsNone(latest["trend_id"])


if __name__ == "__main__":
    unittest.main()
