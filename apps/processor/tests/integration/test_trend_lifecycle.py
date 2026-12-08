"""EVALUATE_TRENDS with lifecycle v2 against a real MongoDB (v0.4 round 2, ADR-0019)."""

from __future__ import annotations

import itertools
import os
import unittest
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from trend_processor.config import Settings
from trend_processor.processing.lifecycle import OPEN_TREND_STATUSES
from trend_processor.steps.base import StepContext
from trend_processor.steps.evaluate_trends import EvaluateTrendsStep
from trend_processor.storage.mongo import OBSERVATIONS, connect, ensure_indexes
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    RUN_DOCUMENTS,
    TOPIC_ANALYSES,
    TOPICS,
    TREND_OBSERVATIONS,
    TRENDS,
    ensure_processing_indexes,
)
from trend_processor.worker.schemas import JobInput

T = datetime(2026, 11, 4, 12, tzinfo=timezone.utc)
PARAMETERS = {
    "max_item_age_hours": 720, "cluster_window_hours": 168, "trend_window_hours": 6, "baseline_windows": 4,
    "min_cluster_size": 8, "min_samples": 2, "umap_neighbors": 15, "umap_components": 2, "seed": 42,
    "topic_match_threshold": 0.8, "topic_namespace": "series-a", "coverage_start": "2026-10-01T00:00:00+00:00",
    "score": {"n_star": 10.0, "k_b": 2.0, "k_v": 2.0, "rho": 0.5, "w_b": 0.4, "w_v": 0.3, "w_s": 0.3},
    "lifecycle": {"min_items_enough_data": 5, "min_channels_spread": 3, "change_ratio": 1.5, "stable_observations": 3,
                  "falling_windows_to_end": 2, "mode": "v2"},
    "detection": {"baseline_days": 1, "min_baseline_total": 10},
}
OTHERS_PER_WINDOW = 25
OFFSETS = itertools.count()


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class TrendLifecycleIntegrationTests(unittest.TestCase):
    """A trend opens, rises, falls, ends and heats up again as wave 2 of the same trend."""

    @classmethod
    def setUpClass(cls) -> None:
        """Use an isolated database."""

        settings = Settings.from_env()
        cls.settings = replace(settings, mongo=replace(settings.mongo, database="processor_lifecycle_it"))
        cls.client = connect(cls.settings.mongo)
        cls.db = cls.client[cls.settings.mongo.database]
        cls.client.drop_database(cls.settings.mongo.database)
        ensure_indexes(cls.db)
        ensure_processing_indexes(cls.db)

    @classmethod
    def tearDownClass(cls) -> None:
        """Drop the test database."""

        cls.client.drop_database(cls.settings.mongo.database)
        cls.client.close()

    def setUp(self) -> None:
        """Isolate each lifecycle scenario while retaining the shared test database indexes."""

        for name in self.db.list_collection_names():
            self.db[name].delete_many({})

    def seed_run(self, run_id: str, evaluated_at: datetime, topics: dict[str, int]) -> None:
        """Store what EVALUATE_TRENDS reads for a run.

        Every run selects `OTHERS_PER_WINDOW` unrelated documents per 6-hour window over the 4 days before T,
        plus `count` documents of each topic published in the hour before T, each from its own channel.
        """

        documents, assignments, observations = [], [], []
        for window in range(16):
            for n in range(OTHERS_PER_WINDOW):
                documents.append({"run_id": run_id, "document_id": f"{run_id}-other-{window}-{n}",
                                  "published_at": evaluated_at - timedelta(hours=6 * window + 1), "evaluated_at": evaluated_at})
        for topic_id, count in topics.items():
            self.db[TOPICS].update_one({"_id": topic_id}, {"$set": {"name": topic_id}}, upsert=True)
            for n in range(count):
                item_id = f"{run_id}-{topic_id}-{n}"
                published = evaluated_at - timedelta(minutes=30)
                documents.append({"run_id": run_id, "document_id": f"doc-{item_id}", "published_at": published,
                                  "evaluated_at": evaluated_at})
                assignments.append({"run_id": run_id, "topic_id": topic_id, "document_id": f"doc-{item_id}",
                                    "content_item_id": item_id, "source": "news", "published_at": published})
                observations.append({"_id": f"obs-{item_id}", "content_item_id": item_id, "source": "news",
                                     "collected_at": datetime(2026, 10, 1, tzinfo=timezone.utc),
                                     "author": {"external_id": f"author-{item_id}"}, "discovery": {"scope": "keyword"},
                                     "kafka": {"topic": "raw", "partition": 0, "offset": next(OFFSETS)}})
        self.db[RUN_DOCUMENTS].insert_many(documents)
        if assignments:
            self.db[ASSIGNMENTS].insert_many(assignments)
            self.db[OBSERVATIONS].insert_many(observations)

    def evaluate(self, run_id: str, evaluated_at: datetime, general_end_analyses: int = 1, **detection: object) -> dict:
        """Run EVALUATE_TRENDS once and return its counters; `detection` overrides more detection parameters."""

        parameters = {**PARAMETERS, "detection": {**PARAMETERS["detection"], "general_end_analyses": general_end_analyses, **detection}}
        job_input = JobInput.model_validate({"kind": "EVALUATE", "evaluated_at": evaluated_at.isoformat(), "parameters": parameters})
        return EvaluateTrendsStep(self.settings)(job_input, StepContext(job_id=str(uuid.uuid4()), run_id=run_id)).counts

    def test_waves_retry_migration_and_namespace(self) -> None:
        """One trend carries both waves; a retry repeats the run; a v1 trend gets a pre-trend share; other namespaces stay."""

        foreign = {"_id": "foreign-trend", "topic_id": "gold", "status": "RISING", "namespace": "series-b", "last_run_id": "x",
                   "created_at": T - timedelta(days=1), "pre_trend_share": 0.0, "candidate_since": T - timedelta(days=1),
                   "peak_share": 0.5, "share_24h": 0.5, "wave": 1, "waves": []}
        legacy = {"_id": "legacy-trend", "topic_id": "olympia", "status": "PEAKED", "namespace": "series-a", "last_run_id": "x",
                  "created_at": T - timedelta(days=1), "inactive_streak": 0}
        self.db[TRENDS].insert_many([foreign, legacy])

        # gold opens (z far above 6), rises, falls, confirms end across 2 low runs, then heats up again.
        steps = [(0, {"gold": 30, "olympia": 10}), (6, {"gold": 60}), (12, {"gold": 20}), (18, {"gold": 1}), (24, {"gold": 1}), (30, {"gold": 40})]
        for hours, topics in steps:
            self.seed_run(f"run-{hours}", T + timedelta(hours=hours), topics)
            self.evaluate(f"run-{hours}", T + timedelta(hours=hours))

        gold = list(self.db[TRENDS].find({"topic_id": "gold", "namespace": "series-a"}))
        self.assertEqual(len(gold), 1)
        statuses = [row["status"] for row in self.db[TREND_OBSERVATIONS].find({"trend_id": gold[0]["_id"]}).sort("observed_at", 1)]
        self.assertEqual(statuses, ["CANDIDATE", "RISING", "FALLING", "FALLING", "ENDED", "RISING"])
        self.assertEqual((gold[0]["status"], gold[0]["wave"], len(gold[0]["waves"])), ("RISING", 2, 2))
        self.assertIsNone(gold[0]["ended_at"])
        # Spread numbers are stored with every trend update (v0.5 round 3).
        self.assertGreater(gold[0]["dynamics"]["posts"], 0)
        self.assertEqual(len(gold[0]["dynamics"]["windows"]), 8)

        # A retry of the last run repeats it instead of starting wave 3.
        self.evaluate("run-30", T + timedelta(hours=30))
        again = self.db[TRENDS].find_one({"_id": gold[0]["_id"]})
        self.assertEqual((again["status"], again["wave"], len(again["waves"])), ("RISING", 2, 2))

        legacy_after = self.db[TRENDS].find_one({"_id": "legacy-trend"})
        self.assertIsNotNone(legacy_after["pre_trend_share"])
        self.assertEqual(legacy_after["wave"], 1)

        self.assertEqual(self.db[TRENDS].find_one({"_id": "foreign-trend"})["last_run_id"], "x")


    def test_human_decisions(self) -> None:
        """Hidden topics open nothing and lose their open trend; user dismissals stick; a user's EVENT beats GENERAL."""

        at = T + timedelta(days=30)
        self.seed_run("m-0", at, {"spam": 30, "kept": 30, "general-llm": 30, "general-user": 30})
        self.db[TOPICS].update_one({"_id": "spam"}, {"$set": {"hidden": {"reason": "SPAM", "note": "", "at": at}}})
        for topic in ("general-llm", "general-user"):
            self.db[TOPICS].update_one({"_id": topic}, {"$set": {"analysis": {"scope": "GENERAL", "flagged": False}}})
        self.db[TOPICS].update_one({"_id": "general-user"}, {"$set": {"category_override": {"value": "EVENT", "updated_at": at}}})
        counts = self.evaluate("m-0", at)
        opened = {row["topic_id"] for row in self.db[TRENDS].find({"created_by_run_id": "m-0"})}
        self.assertEqual(opened, {"kept", "general-user"})
        self.assertEqual(counts["topics_suppressed_manual"], 1)

        # Hiding a topic with an open trend dismisses the trend at the next run.
        self.db[TOPICS].update_one({"_id": "kept"}, {"$set": {"hidden": {"reason": "DUPLICATE", "note": "", "at": at}}})
        later = at + timedelta(hours=6)
        self.seed_run("m-1", later, {"kept": 60, "general-user": 60})
        self.evaluate("m-1", later)
        kept = self.db[TRENDS].find_one({"topic_id": "kept", "created_by_run_id": "m-0"})
        self.assertEqual(kept["status"], "DISMISSED")
        reasons = self.db[TREND_OBSERVATIONS].find_one({"trend_id": kept["_id"], "run_id": "m-1"})["reasons"]
        self.assertIn("MANUAL_HIDDEN", reasons)

        # A user's dismissal survives runs, and the topic opens no new trend while blocked.
        user_trend = self.db[TRENDS].find_one({"topic_id": "general-user"})
        self.db[TRENDS].update_one({"_id": user_trend["_id"]}, {"$set": {"status": "DISMISSED", "dismissed_by": "USER",
                                                                         "dismissal": {"reason": "FALSE_ALARM", "status_before": user_trend["status"]}}})
        self.db[TOPICS].update_one({"_id": "general-user"}, {"$set": {"trend_blocked_until": later + timedelta(days=7)}})
        last = later + timedelta(hours=6)
        self.seed_run("m-2", last, {"general-user": 120})
        self.evaluate("m-2", last)
        self.assertEqual(self.db[TRENDS].find_one({"_id": user_trend["_id"]})["status"], "DISMISSED")
        self.assertEqual(self.db[TRENDS].count_documents({"topic_id": "general-user"}), 1)
        # A retry of the run that saw the trend before the dismissal must not reopen it either.
        self.evaluate("m-1", later)
        self.assertEqual(self.db[TRENDS].find_one({"_id": user_trend["_id"]})["dismissed_by"], "USER")
        self.assertEqual(self.db[TRENDS].find_one({"_id": user_trend["_id"]})["status"], "DISMISSED")

    def test_trend_ends_when_its_topic_turns_general(self) -> None:
        """A trend whose topic is re-analyzed as GENERAL ends with SCOPE_GENERAL and is not revived; a user's EVENT keeps it."""

        at = T + timedelta(days=60)
        self.seed_run("g-0", at, {"drift": 30, "drift-kept": 30})
        self.db[TOPICS].update_one({"_id": "drift"}, {"$set": {"analysis": {"scope": "EVENT", "flagged": False, "name": "Ra mắt iPhone Duo",
                                                                            "summary": "Apple ra mắt."}}})
        self.evaluate("g-0", at)
        trend = self.db[TRENDS].find_one({"topic_id": "drift"})
        self.assertEqual(trend["topic_at_open"], {"name": "Ra mắt iPhone Duo", "summary": "Apple ra mắt.", "scope": "EVENT"})
        kept = self.db[TRENDS].find_one({"topic_id": "drift-kept"})
        self.assertEqual(kept["topic_at_open"], {"name": "drift-kept", "summary": None, "scope": None})

        # Both topics drift into GENERAL; the user keeps drift-kept as an event.
        for topic in ("drift", "drift-kept"):
            self.db[TOPICS].update_one({"_id": topic}, {"$set": {"analysis.scope": "GENERAL", "analysis.name": "Tin iPhone"}})
        self.db[TOPICS].update_one({"_id": "drift-kept"}, {"$set": {"category_override": {"value": "EVENT", "updated_at": at}}})
        later = at + timedelta(hours=6)
        self.seed_run("g-1", later, {"drift": 60, "drift-kept": 60})
        counts = self.evaluate("g-1", later)
        ended = self.db[TRENDS].find_one({"_id": trend["_id"]})
        self.assertEqual((ended["status"], ended["ended_at"].replace(tzinfo=timezone.utc)), ("ENDED", later))
        self.assertEqual(ended["topic_at_open"]["scope"], "EVENT")
        self.assertIn("SCOPE_GENERAL", self.db[TREND_OBSERVATIONS].find_one({"trend_id": trend["_id"], "run_id": "g-1"})["reasons"])
        self.assertEqual(counts["trends_ended_scope_general"], 1)
        self.assertNotEqual(self.db[TRENDS].find_one({"_id": kept["_id"]})["status"], "ENDED")

        # Still GENERAL and rising again: no revival and no new trend.
        last = later + timedelta(hours=6)
        self.seed_run("g-2", last, {"drift": 120})
        self.evaluate("g-2", last)
        self.assertEqual(self.db[TRENDS].find_one({"_id": trend["_id"]})["status"], "ENDED")
        self.assertEqual(self.db[TRENDS].count_documents({"topic_id": "drift"}), 1)

    def test_trend_of_an_archived_topic_ends(self) -> None:
        """An open trend whose topic was last continued longer than ARCHIVED_AFTER ago ends with TOPIC_ARCHIVED.

        Lifecycle signals usually close such a trend first; the rule is the safety net of plan v0.8 section 3.9,
        so the test sets an old `last_seen_at` while the members still look like a rising trend.
        """

        at = T + timedelta(days=90)
        self.seed_run("a-0", at, {"archived": 30})
        self.db[TOPICS].update_one({"_id": "archived"}, {"$set": {"analysis": {"scope": "EVENT", "flagged": False}}})
        self.evaluate("a-0", at)
        trend = self.db[TRENDS].find_one({"topic_id": "archived"})
        later = at + timedelta(hours=6)
        self.seed_run("a-1", later, {"archived": 60})
        self.evaluate("a-1", later)
        self.assertIn(self.db[TRENDS].find_one({"_id": trend["_id"]})["status"], OPEN_TREND_STATUSES)

        self.db[TOPICS].update_one({"_id": "archived"}, {"$set": {"last_seen_at": later - timedelta(days=9)}})
        last = later + timedelta(hours=6)
        self.seed_run("a-2", last, {"archived": 120})
        counts = self.evaluate("a-2", last)
        ended = self.db[TRENDS].find_one({"_id": trend["_id"]})
        self.assertEqual(ended["status"], "ENDED")
        self.assertIn("TOPIC_ARCHIVED", self.db[TREND_OBSERVATIONS].find_one({"trend_id": trend["_id"], "run_id": "a-2"})["reasons"])
        self.assertEqual(counts["trends_ended_topic_archived"], 1)

    def test_general_must_repeat_before_the_trend_ends(self) -> None:
        """With general_end_analyses 2, one GENERAL analysis keeps the trend; the second in a row ends it."""

        at = T + timedelta(days=90)
        self.seed_run("h-0", at, {"flip": 30})
        self.db[TOPICS].update_one({"_id": "flip"}, {"$set": {"analysis": {"scope": "EVENT", "flagged": False, "name": "Sự kiện"}}})
        self.evaluate("h-0", at, general_end_analyses=2)
        trend = self.db[TRENDS].find_one({"topic_id": "flip"})

        def analysed(run_id: str, when: datetime, scope: str) -> None:
            """Record an analysis of the topic as ANALYZE_TOPICS would."""

            self.db[TOPICS].update_one({"_id": "flip"}, {"$set": {"analysis.scope": scope}})
            self.db[TOPIC_ANALYSES].insert_one({"_id": f"flip:{run_id}", "topic_id": "flip", "run_id": run_id, "evaluated_at": when,
                                                "scope": scope})

        analysed("h-0", at, "EVENT")
        first = at + timedelta(hours=6)
        analysed("h-1", first, "GENERAL")
        self.seed_run("h-1", first, {"flip": 60})
        counts = self.evaluate("h-1", first, general_end_analyses=2)
        self.assertEqual((counts.get("trends_kept_scope_general"), counts.get("trends_ended_scope_general", 0)), (1, 0))
        self.assertNotEqual(self.db[TRENDS].find_one({"_id": trend["_id"]})["status"], "ENDED")

        second = first + timedelta(hours=6)
        analysed("h-2", second, "GENERAL")
        self.seed_run("h-2", second, {"flip": 90})
        counts = self.evaluate("h-2", second, general_end_analyses=2)
        self.assertEqual(counts["trends_ended_scope_general"], 1)
        self.assertEqual(self.db[TRENDS].find_one({"_id": trend["_id"]})["status"], "ENDED")

    def test_container_trend_ends_at_first_general(self) -> None:
        """A trend opened on an event inside an already GENERAL topic ends at the first GENERAL again (TOPIC_DRIFTED, ADR-0027).

        A trend on a topic that was not GENERAL before opening still waits for `general_end_analyses` analyses.
        """

        at = T + timedelta(days=120)

        def analysed(topic: str, run_id: str, when: datetime, scope: str) -> None:
            """Record an analysis of the topic as ANALYZE_TOPICS would."""

            self.db[TOPICS].update_one({"_id": topic}, {"$set": {"analysis": {"scope": scope, "flagged": False, "name": topic}}}, upsert=True)
            self.db[TOPIC_ANALYSES].insert_one({"_id": f"{topic}:{run_id}", "topic_id": topic, "run_id": run_id, "evaluated_at": when,
                                                "scope": scope})

        # The container was GENERAL before; an event inside it is analyzed as EVENT when the trend opens.
        analysed("container", "c-prev", at - timedelta(hours=6), "GENERAL")
        self.seed_run("c-0", at, {"container": 30, "plain": 30})
        analysed("container", "c-0", at, "EVENT")
        analysed("plain", "c-0", at, "EVENT")
        self.evaluate("c-0", at, general_end_analyses=2)
        container = self.db[TRENDS].find_one({"topic_id": "container"})
        plain = self.db[TRENDS].find_one({"topic_id": "plain"})
        self.assertEqual((container["scope_before_open"], plain["scope_before_open"]), ("GENERAL", None))

        later = at + timedelta(hours=6)
        analysed("container", "c-1", later, "GENERAL")
        analysed("plain", "c-1", later, "GENERAL")
        self.seed_run("c-1", later, {"container": 60, "plain": 60})
        counts = self.evaluate("c-1", later, general_end_analyses=2)
        self.assertEqual(self.db[TRENDS].find_one({"_id": container["_id"]})["status"], "ENDED")
        self.assertIn("TOPIC_DRIFTED", self.db[TREND_OBSERVATIONS].find_one({"trend_id": container["_id"], "run_id": "c-1"})["reasons"])
        self.assertEqual((counts["trends_ended_topic_drifted"], counts.get("trends_ended_scope_general", 0)), (1, 0))
        self.assertNotEqual(self.db[TRENDS].find_one({"_id": plain["_id"]})["status"], "ENDED")
        self.assertEqual((container["container_at_open"], plain["container_at_open"]), (True, False))

    def test_confident_container_rule_ignores_a_near_threshold_general(self) -> None:
        """Under `container_rule` confident, a GENERAL at 0.55 right before opening is no container (plan v0.8 V8).

        That trend then waits for `general_end_analyses` GENERAL analyses; a GENERAL at 0.9 still makes a container.
        """

        at = T + timedelta(days=150)

        def analysed(topic: str, run_id: str, when: datetime, scope: str, general: float) -> None:
            """Record an analysis with its GENERAL probability as ANALYZE_TOPICS would."""

            self.db[TOPICS].update_one({"_id": topic}, {"$set": {"analysis": {"scope": scope, "flagged": False, "name": topic}}}, upsert=True)
            self.db[TOPIC_ANALYSES].insert_one({"_id": f"{topic}:{run_id}", "topic_id": topic, "run_id": run_id, "evaluated_at": when,
                                                "scope": scope, "scope_probabilities": {"GENERAL": general}})

        confident = {"container_rule": "confident", "container_min_probability": 0.7, "container_min_streak": 2}
        analysed("flip", "f-prev2", at - timedelta(hours=12), "EVENT", 0.2)
        analysed("flip", "f-prev", at - timedelta(hours=6), "GENERAL", 0.55)
        analysed("sure", "f-prev", at - timedelta(hours=6), "GENERAL", 0.9)
        self.seed_run("f-0", at, {"flip": 30, "sure": 30})
        analysed("flip", "f-0", at, "EVENT", 0.3)
        analysed("sure", "f-0", at, "EVENT", 0.3)
        self.evaluate("f-0", at, general_end_analyses=2, **confident)
        flip = self.db[TRENDS].find_one({"topic_id": "flip"})
        sure = self.db[TRENDS].find_one({"topic_id": "sure"})
        self.assertEqual((flip["scope_before_open"], flip["container_at_open"]), ("GENERAL", False))
        self.assertEqual((sure["scope_before_open"], sure["container_at_open"]), ("GENERAL", True))

        later = at + timedelta(hours=6)
        analysed("flip", "f-1", later, "GENERAL", 0.6)
        analysed("sure", "f-1", later, "GENERAL", 0.6)
        self.seed_run("f-1", later, {"flip": 60, "sure": 60})
        counts = self.evaluate("f-1", later, general_end_analyses=2, **confident)
        self.assertNotEqual(self.db[TRENDS].find_one({"_id": flip["_id"]})["status"], "ENDED")
        self.assertEqual(self.db[TRENDS].find_one({"_id": sure["_id"]})["status"], "ENDED")
        self.assertEqual(counts["trends_ended_topic_drifted"], 1)


if __name__ == "__main__":
    unittest.main()
