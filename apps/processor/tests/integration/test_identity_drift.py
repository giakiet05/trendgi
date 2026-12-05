"""Topic identity on splits, absorbed duplicates and same-run story-drift ends against a real MongoDB (v0.9.1 plan 3.7, 3.9)."""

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
from trend_processor.steps.analyze_trends import end_drifted_trends
from trend_processor.steps.base import StepContext
from trend_processor.steps.evaluate_trends import observation_id
from trend_processor.steps.match_topics import MatchTopicsStep
from trend_processor.storage.mongo import connect, ensure_indexes
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_CLUSTERS,
    RUN_DOCUMENTS,
    TOPICS,
    TREND_ANALYSES,
    TREND_OBSERVATIONS,
    TRENDS,
    ensure_processing_indexes,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 12, 4, 6, tzinfo=timezone.utc)
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 48, "trend_window_hours": 6, "baseline_windows": 4,
    "min_cluster_size": 8, "min_samples": 2, "umap_neighbors": 15, "umap_components": 2, "seed": 42,
    "topic_match_threshold": 0.8, "topic_match_mode": "shared_items", "topic_match_min_overlap": 0.2,
    "topic_match_min_topic_share": 0.25,
    "score": {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2},
    "detection": {"baseline_days": 1, "min_baseline_total": 10},
}
GOLD, STORM, RAIL = (np.array(vector, dtype=np.float32) for vector in ([1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]))


def item_ids(prefix: str, count: int) -> list[str]:
    """Return `count` content item IDs `prefix-<n>`."""

    return [f"{prefix}-{n:03d}" for n in range(count)]


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class IdentityDriftIntegrationTests(unittest.TestCase):
    """MATCH_TOPICS anchors and absorbed marks, and the ANALYZE_TRENDS story-drift pass, on stored state."""

    @classmethod
    def setUpClass(cls) -> None:
        """Use an isolated database."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_identity_it"),
                               embedding=EmbeddingSettings("local", "fake-model", "rev1", "Query: ", 512, 4, 16))
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    def setUp(self) -> None:
        """Start every test from an empty database."""

        for name in self.db.list_collection_names():
            self.db[name].delete_many({})

    def seed_run(self, run_id: str, evaluated_at: datetime, clusters: dict[int, tuple[list[str], np.ndarray, list[str], list[str]]]) -> None:
        """Store selected documents and clusters (with representative and sample items) as CLUSTER_DOCUMENTS would."""

        documents, records = [], []
        for label, (items, centroid, representatives, samples) in clusters.items():
            for item_id in items:
                documents.append({"run_id": run_id, "document_id": f"doc-{item_id}", "content_item_id": item_id, "source": "news",
                                  "published_at": evaluated_at - timedelta(hours=1), "evaluated_at": evaluated_at,
                                  "excluded_reason": None, "cluster_label": label})
            records.append({"run_id": run_id, "label": label, "centroid": Binary(to_binary(centroid)), "size": len(items),
                            "keywords": [{"term": f"term{label}", "weight": 1.0}], "sources": {"news": len(items)},
                            "representative_document_ids": [f"doc-{item}" for item in representatives],
                            "sample_document_ids": [f"doc-{item}" for item in samples]})
        self.db[RUN_DOCUMENTS].insert_many(documents)
        self.db[RUN_CLUSTERS].insert_many(records)

    def match(self, run_id: str, evaluated_at: datetime) -> dict:
        """Run MATCH_TOPICS once and return its counters."""

        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(), "parameters": PARAMETERS})
        return MatchTopicsStep(self.settings)(job_input, StepContext(job_id=str(uuid.uuid4()), run_id=run_id)).counts

    def topic_of(self, run_id: str, item_id: str) -> str:
        """Return the topic a run assigned to an item."""

        return self.db[ASSIGNMENTS].find_one({"run_id": run_id, "content_item_id": item_id})["topic_id"]

    def test_anchor_holder_keeps_the_identity_and_retries_agree(self) -> None:
        """The 40-item part holding the evidence keeps the mixed topic; the 45-item part becomes a new topic."""

        story_a, story_b, others = item_ids("a", 40), item_ids("b", 45), item_ids("o", 16)
        self.seed_run("r1", T, {0: (story_a + story_b + others, GOLD, story_a[:3], story_a[3:7] + story_b[:3]),
                                1: (item_ids("s", 30), STORM, [], [])})
        self.match("r1", T)
        topic = self.topic_of("r1", "a-000")

        later = T + timedelta(hours=6)
        self.seed_run("r2", later, {0: (story_b + item_ids("nb", 32), GOLD, [], []), 1: (story_a + item_ids("na", 62), RAIL, [], []),
                                    2: (item_ids("s", 30), STORM, [], [])})
        self.match("r2", later)
        self.assertEqual(self.topic_of("r2", "a-000"), topic)
        self.assertNotEqual(self.topic_of("r2", "b-000"), topic)
        # A retry reads anchors from r1's clusters, not from the topic r2 already rewrote.
        self.match("r2", later)
        self.assertEqual(self.topic_of("r2", "a-000"), topic)

    def test_absorbed_duplicate_is_hidden_until_continued_again(self) -> None:
        """Two topics of one story merge into one cluster: the other is DORMANT with `absorbed_into`, and active again once continued."""

        first, second, storm = item_ids("d", 30), item_ids("k", 40), item_ids("s", 30)
        self.seed_run("r1", T, {0: (first, GOLD, first[:3], []), 1: (second, GOLD, second[:3], []), 2: (storm, STORM, [], [])})
        self.match("r1", T)
        topic_d, topic_k = self.topic_of("r1", "d-000"), self.topic_of("r1", "k-000")

        later = T + timedelta(hours=6)
        self.seed_run("r2", later, {0: (first + second, GOLD, [], []), 1: (storm, STORM, [], [])})
        counts = self.match("r2", later)
        self.assertEqual(self.topic_of("r2", "d-000"), topic_k)
        stored = self.db[TOPICS].find_one({"_id": topic_d})
        self.assertEqual((counts["topics_absorbed"], stored["lifecycle_status"], stored["absorbed_into"]["topic_id"]), (1, "DORMANT", topic_k))
        self.assertEqual(self.db[TOPICS].find_one({"_id": topic_k})["lifecycle_status"], "ACTIVE")
        self.assertEqual(self.match("r2", later)["topics_absorbed"], 1)

        # A topic marked absorbed that a cluster continues again is shown again.
        self.db[TOPICS].update_one({"_id": topic_k}, {"$set": {"lifecycle_status": "DORMANT", "absorbed_into": {"topic_id": "x", "run_id": "r0"}}})
        latest = later + timedelta(hours=6)
        self.seed_run("r3", latest, {0: (first + second, GOLD, [], []), 1: (storm, STORM, [], [])})
        self.match("r3", latest)
        self.assertEqual(self.topic_of("r3", "k-000"), topic_k)
        stored = self.db[TOPICS].find_one({"_id": topic_k})
        self.assertEqual((stored["lifecycle_status"], stored["absorbed_into"]), ("ACTIVE", None))

    def test_unrelated_holder_does_not_absorb(self) -> None:
        """A small topic swallowed by a dissimilar cluster stays ACTIVE."""

        small, broad, storm = item_ids("e", 20), item_ids("w", 80), item_ids("s", 30)
        self.seed_run("r1", T, {0: (small, RAIL, small[:3], []), 1: (broad, GOLD, broad[:3], []), 2: (storm, STORM, [], [])})
        self.match("r1", T)
        topic_e = self.topic_of("r1", "e-000")
        later = T + timedelta(hours=6)
        self.seed_run("r2", later, {0: (small + broad, GOLD, [], []), 1: (storm, STORM, [], [])})
        self.assertEqual(self.match("r2", later)["topics_absorbed"], 0)
        self.assertEqual(self.db[TOPICS].find_one({"_id": topic_e})["lifecycle_status"], "ACTIVE")

    def seed_trend(self, trend_id: str, *, on_story: str, probabilities: dict[str, float], earlier: list[str] = (),
                   dismissed: bool = False) -> None:
        """Store an open trend the run advanced, its analysis of this run and earlier analysis labels."""

        self.db[TRENDS].insert_one({"_id": trend_id, "topic_id": f"topic-{trend_id}", "status": "RISING", "last_run_id": "run-2",
                                    "namespace": None, "ended_at": None, "dip_share": 0.1,
                                    **({"dismissed_by": "USER"} if dismissed else {}),
                                    "analysis": {"analyzed_run_id": "run-2", "on_story": on_story, "on_story_probabilities": probabilities}})
        self.db[TREND_OBSERVATIONS].insert_one({"_id": observation_id("run-2", trend_id), "trend_id": trend_id, "run_id": "run-2",
                                                "status": "RISING", "reasons": ["RISING_SHARE"]})
        labels = [*earlier, on_story]
        for index, label in enumerate(labels):
            self.db[TREND_ANALYSES].insert_one({"_id": f"{trend_id}:{index}", "trend_id": trend_id, "on_story": label,
                                                "evaluated_at": T - timedelta(hours=6 * (len(labels) - 1 - index))})

    def test_drifted_trends_end_in_the_run_that_found_the_drift(self) -> None:
        """High confidence or a streak ends the trend now; a single weak drift and a user's dismissal are left alone."""

        self.seed_trend("strong", on_story="DRIFTED", probabilities={"DRIFTED": 1.0})
        self.seed_trend("streak", on_story="DRIFTED", probabilities={"DRIFTED": 0.75}, earlier=["ON_STORY", "ABSORBED"])
        self.seed_trend("weak", on_story="DRIFTED", probabilities={"DRIFTED": 0.75}, earlier=["ON_STORY"])
        self.seed_trend("dismissed", on_story="DRIFTED", probabilities={"DRIFTED": 1.0}, dismissed=True)
        self.seed_trend("on-story", on_story="ON_STORY", probabilities={"ON_STORY": 0.9})

        self.assertEqual(end_drifted_trends(self.db, run_id="run-2", evaluated_at=T), ["streak", "strong"])
        strong = self.db[TRENDS].find_one({"_id": "strong"})
        self.assertEqual((strong["status"], strong["ended_at"].replace(tzinfo=timezone.utc), strong["dip_share"], strong["ended_by"]["reason"]),
                         ("ENDED", T, None, "STORY_DRIFTED"))
        observation = self.db[TREND_OBSERVATIONS].find_one({"_id": observation_id("run-2", "strong")})
        self.assertEqual((observation["status"], observation["reasons"]), ("ENDED", ["RISING_SHARE", "STORY_DRIFTED"]))
        for trend_id in ("weak", "dismissed", "on-story"):
            self.assertEqual(self.db[TRENDS].find_one({"_id": trend_id})["status"], "RISING", trend_id)
        # A retry finds nothing left to end and adds no duplicate reason.
        self.assertEqual(end_drifted_trends(self.db, run_id="run-2", evaluated_at=T), [])
        self.assertEqual(self.db[TREND_OBSERVATIONS].find_one({"_id": observation_id("run-2", "strong")})["reasons"],
                         ["RISING_SHARE", "STORY_DRIFTED"])


if __name__ == "__main__":
    unittest.main()
