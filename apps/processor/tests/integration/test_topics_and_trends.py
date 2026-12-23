"""Topics and trends over several runs on a real MongoDB, including the cases that broke the old pipeline."""

from __future__ import annotations

import os
import unittest
from datetime import timedelta
from uuid import uuid7

from scenario import DAY, SOURCES, Scenario, T
from trend_processor.steps.base import JobCancelled

RUN = timedelta(hours=6)


@unittest.skipUnless(os.environ.get("PROCESSOR_INTEGRATION") == "1", "needs MongoDB from docker-compose.test.yml")
class TopicsAndTrendsTests(unittest.TestCase):
    """Every test owns a fresh database."""

    maxDiff = None

    def setUp(self) -> None:
        """Start an empty world."""

        self.world = Scenario("processor_topics_trends_it")
        self.addCleanup(self.world.close)
        self.db = self.world.db

    def test_first_run_writes_every_record(self) -> None:
        """Two stories become two described topics with a trend each; ads and foreign clusters are dropped with a reason."""

        world = self.world
        world.posts("vang", 45)
        world.posts("bao", 30)
        world.posts("qc", 25)
        outcome = world.run(keyword_review_mode="LLM_ASSISTED")
        match = outcome.counts("MATCH_TOPICS")
        self.assertEqual((match["topics_created"], match["clusters_advertising"], match["clusters_not_vietnamese"]), (2, 1, 1))
        gold, storm = world.topic("vang"), world.topic("bao")
        self.assertEqual((gold["name"], gold["matter"], gold["domain"], gold["confirmed"], len(gold["anchor_document_ids"])),
                         ("Tên vang (45)", "Chuyện vang", "NEWS", True, 3))
        analysis = gold["analysis"]
        self.assertEqual((analysis["sentiment"], analysis["risk"], analysis["review_status"], analysis["development"]),
                         ("NEUTRAL", "LOW", "OK", "Diễn biến 45"))
        self.assertIn(analysis["selected_posts"][0]["document_id"], gold["representative_document_ids"])
        self.assertEqual(gold["engagement"]["posts_total"], 45)
        # 45 posts open a trend, 30 do not; both topics get their numbers.
        trend = world.trends(gold["_id"])[0]
        self.assertEqual((trend["status"], trend["posts_24h"], trend["open_reason"], trend["started_at"], trend["peak_posts"]),
                         ("RISING", 45, "confirmed", T, 45))
        self.assertEqual(world.trends(storm["_id"]), [])
        rows = {row["topic_id"]: row for row in self.db["topic_observations"].find()}
        self.assertEqual((rows[gold["_id"]]["trend_id"], rows[storm["_id"]]["opening"]["reason"]), (trend["_id"], "few_posts"))
        reasons = {row["decision"]["reason"] for row in self.db["run_clusters"].find({"decision.action": "DROPPED"})}
        self.assertEqual(reasons, {"ADVERTISING", "NOT_VIETNAMESE"})
        proposal = self.db["keyword_proposals"].find_one({"topic_id": gold["_id"]})
        self.assertEqual((proposal["status"], proposal["review"]["score"]), ("PENDING", 90))
        # Posts of dropped clusters belong to no topic.
        self.assertEqual(self.db["topic_assignments"].count_documents({}), 75)

    def test_identity_is_written_once(self) -> None:
        """A growing topic gets new content and new events, but keeps its name, matter and anchors."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        first = world.topic("vang")
        world.posts("vang", 60, at=T + RUN, spread_hours=5)
        outcome = world.run(T + RUN)
        second = world.topic("vang")
        self.assertEqual(outcome.counts("ANALYZE_TOPICS")["topics_analyzed"], 1)
        for key in ("_id", "name", "subject", "matter", "domain", "anchor_document_ids", "identity_run_id"):
            self.assertEqual(second[key], first[key], key)
        self.assertEqual(second["analysis"]["summary"], "Tóm tắt vang, 105 bài")
        self.assertEqual([event["text"] for event in second["events"]], ["Diễn biến 45", "Diễn biến 105"])
        self.assertEqual(self.db["topic_analyses"].count_documents({"topic_id": first["_id"]}), 2)

    def test_unchanged_topic_costs_nothing(self) -> None:
        """A second run over the same posts reuses the content and the cached judgement."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        calls = dict(world.model.calls)
        outcome = world.run(T + timedelta(hours=1))
        self.assertEqual(outcome.counts("ANALYZE_TOPICS")["topics_reused"], 1)
        self.assertEqual((world.model.calls["write"], world.model.calls["review"]), (calls["write"], calls["review"]))

    def test_two_stories_of_one_person_stay_apart(self) -> None:
        """Hau Hoang: a film story a week after the divorce is as near in meaning, yet becomes its own topic."""

        world = self.world
        world.posts("hauhoang-lyhon", 60)
        world.posts("bao", 30)
        world.run()
        divorce = world.topic("hauhoang-lyhon")
        later = T + 8 * DAY
        world.posts("hauhoang-phim", 60, at=later)
        world.posts("bao", 30, at=later)
        outcome = world.run(later)
        cluster = self.db["run_clusters"].find_one({"run_id": outcome.run_id, "decision.topic_id": world.topic("hauhoang-phim")["_id"]})
        compared = next(entry for entry in cluster["decision"]["compared"] if entry["topic_id"] == divorce["_id"])
        self.assertGreater(compared["similarity"], 0.9)
        self.assertLess(compared["same"], 0.7)
        self.assertEqual(cluster["decision"]["action"], "CREATED")
        self.assertEqual(self.db["topics"].find_one({"_id": divorce["_id"]})["name"], divorce["name"])

    def test_a_part_does_not_take_over_a_broad_topic(self) -> None:
        """U17: a story whose early posts sat in the V-League topic does not inherit its ID, with or without the model."""

        for mode in ("full", "none"):
            with self.subTest(mode=mode):
                world = Scenario("processor_topics_u17_it")
                try:
                    world.posts("vleague", 120)
                    world.posts("bao", 30)
                    world.run(analysis_mode=mode)
                    league = world.topic("vleague")
                    # Ten of the U17 posts were read as V-League posts in the first run.
                    early = world.posts("u17", 10)
                    world.db["topic_assignments"].insert_many([{
                        "_id": f"live:{doc}", "namespace": None, "document_id": doc, "published_at": T - timedelta(hours=2), "topic_id": league["_id"],
                        "cluster_topic_id": league["_id"], "cluster_run_id": league["last_run_id"], "run_id": league["last_run_id"], "before": None}
                        for doc in early])
                    world.posts("u17", 50, at=T + RUN, spread_hours=5)
                    world.run(T + RUN, analysis_mode=mode)
                    self.assertNotEqual(world.topic("u17")["_id"], league["_id"])
                    self.assertEqual(world.topic("vleague")["_id"], league["_id"])
                finally:
                    world.close()

    def test_a_topic_that_returns_opens_a_second_trend(self) -> None:
        """Hot, quiet for eight runs, hot again: one topic with one identity and two trends; every run has its numbers."""

        world = self.world
        world.posts("vang", 60)
        world.run()
        topic = world.topic("vang")
        moment = T
        # Nothing new is posted: 24 hours later the trend turns quiet, and the eighth quiet run ends it.
        statuses = []
        while (not statuses or statuses[-1] != "ENDED") and len(statuses) < 20:
            moment += RUN
            world.run(moment)
            statuses.append(world.trends(topic["_id"])[0]["status"])
        ended = world.trends(topic["_id"])[0]
        self.assertEqual((ended["end_reason"], ended["ended_at"], ended["low_streak"], ended["peak_posts"]), ("COOLED_DOWN", moment, 8, 60))
        rows = list(self.db["topic_observations"].find({"topic_id": topic["_id"]}).sort("observed_at", 1))
        self.assertEqual(len(rows), len(statuses) + 1)
        self.assertTrue(all(row["trend_id"] == ended["_id"] for row in rows))
        # New posts of the same story three days later.
        moment += 3 * DAY
        world.posts("vang", 50, at=moment)
        world.run(moment)
        trends = world.trends(topic["_id"])
        self.assertEqual([trend["status"] for trend in trends], ["ENDED", "RISING"])
        self.assertEqual((trends[1]["started_at"], trends[1]["peak_posts"], trends[0]["peak_posts"]), (moment, 50, 60))
        self.assertEqual(world.topic("vang")["name"], topic["name"])

    def test_an_open_trend_without_any_post_still_gets_its_numbers(self) -> None:
        """When every post left the window, the trend gets a row with zeros instead of a hole."""

        world = self.world
        world.posts("vang", 60)
        world.run()
        topic = world.topic("vang")
        late = T + 9 * DAY
        world.posts("bao", 30, at=late)
        outcome = world.run(late)
        row = self.db["topic_observations"].find_one({"_id": f"{outcome.run_id}:{topic['_id']}"})
        # Zero against zero is no change, so after a nine-day gap between runs the label stays as it was.
        self.assertEqual((row["posts"], row["posts_24h"], row["low_streak"], row["trend_status"]), (0, 0, 1, "RISING"))

    def test_source_outage_does_not_end_a_trend(self) -> None:
        """Without crawls the quiet streak is frozen and marked; the same silence with live crawlers counts."""

        world = self.world
        world.posts("vang", 60)
        fresh = dict.fromkeys(SOURCES, T)
        world.run(last_success=fresh)
        topic = world.topic("vang")
        moment = T + 2 * DAY
        outcome = world.run(moment, last_success={**dict.fromkeys(SOURCES, moment), "tiktok": T})
        row = self.db["topic_observations"].find_one({"_id": f"{outcome.run_id}:{topic['_id']}"})
        self.assertEqual((row["down_sources"]["tiktok"], row["low_streak"], row["posts_24h"]), ("NO_CRAWL", 0, 0))
        outcome = world.run(moment + RUN)
        row = self.db["topic_observations"].find_one({"_id": f"{outcome.run_id}:{topic['_id']}"})
        self.assertEqual((row["down_sources"], row["low_streak"]), ({}, 1))

    def test_everything_works_without_the_model(self) -> None:
        """With the LLM off no call is made, topics continue by shared posts and trends open by growth."""

        world = self.world
        world.posts("vang", 45)
        world.run(analysis_mode="none")
        first = world.topic("vang")
        self.assertEqual((first["confirmed"], first["matter"], first["analysis"], dict(world.model.calls)), (False, None, None, {}))
        self.assertTrue(first["name"].startswith("vang đây là bài đăng"))
        self.assertEqual(world.trends(first["_id"])[0]["open_reason"], "growing")
        world.posts("vang", 15, at=T + RUN, spread_hours=5)
        world.run(T + RUN, analysis_mode="none")
        self.assertEqual(world.topic("vang")["_id"], first["_id"])
        # Switching the model on judges the topic first and only then writes its permanent identity.
        world.run(T + RUN + timedelta(hours=1))
        self.assertEqual((world.topic("vang")["_id"], world.topic("vang")["matter"]), (first["_id"], "Chuyện vang"))

    def test_provider_outage_never_creates_an_unchecked_topic(self) -> None:
        """While judging fails, known topics continue by shared posts and new clusters wait for the next run."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        topic = world.topic("vang")
        world.model.fail_judge = True
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        world.posts("vang", 10, at=T + RUN, spread_hours=5)
        outcome = world.run(T + RUN)
        match = outcome.counts("MATCH_TOPICS")
        self.assertEqual((match["clusters_joined"], match["clusters_skipped"], match["topics_created"], match["clusters_judge_failed"]), (1, 1, 0, 2))
        self.assertEqual([row["_id"] for row in self.db["topics"].find()], [topic["_id"]])
        world.model.fail_judge = False
        world.run(T + RUN + timedelta(hours=1))
        self.assertEqual(world.topic("bao")["matter"], "Chuyện bao")

    def test_a_failed_writer_is_caught_up_by_the_next_run(self) -> None:
        """The run completes without content; the next one writes it."""

        world = self.world
        world.posts("vang", 45)
        world.model.fail_writer = True
        outcome = world.run()
        self.assertEqual(outcome.counts("ANALYZE_TOPICS")["topics_failed"], 1)
        self.assertEqual((world.topic("vang")["matter"], len(world.trends(world.topic("vang")["_id"]))), (None, 1))
        world.model.fail_writer = False
        world.run(T + RUN)
        self.assertEqual(world.topic("vang")["matter"], "Chuyện vang")

    def test_human_decisions(self) -> None:
        """Hiding a topic ends its trend and skips the model; a dismissed trend stays dismissed and blocks a new one."""

        world = self.world
        world.posts("vang", 45)
        world.posts("bao", 45)
        world.run()
        gold, storm = world.topic("vang"), world.topic("bao")
        self.db["topics"].update_one({"_id": gold["_id"]}, {"$set": {"hidden": {"reason": "SPAM"}}})
        self.db["topics"].update_one({"_id": storm["_id"]}, {"$set": {"trend_blocked_until": T + 7 * DAY, "name_override": "Bão do người đặt"}})
        self.db["trends"].update_one({"topic_id": storm["_id"]}, {"$set": {"status": "DISMISSED", "dismissed_by": "USER"}})
        outcome = world.run(T + RUN)
        self.assertEqual(outcome.counts("ANALYZE_TOPICS")["topics_skipped_manual"], 1)
        self.assertEqual((world.trends(gold["_id"])[0]["status"], world.trends(gold["_id"])[0]["end_reason"]), ("ENDED", "TOPIC_HIDDEN"))
        self.assertEqual([trend["status"] for trend in world.trends(storm["_id"])], ["DISMISSED"])
        self.assertEqual(world.topic("bao")["name_override"], "Bão do người đặt")

    def test_namespaces_do_not_see_each_other(self) -> None:
        """A backtest series starts empty and leaves live topics alone."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        live = world.snapshot()["topics"]
        world.run(T, topic_namespace="series-a")
        self.assertEqual({key: row for key, row in world.snapshot()["topics"].items() if row["namespace"] is None}, live)
        self.assertEqual(self.db["topics"].count_documents({"namespace": "series-a"}), 1)
        self.assertEqual(self.db["trends"].count_documents({"namespace": "series-a"}), 1)

    def history(self) -> str:
        """Build two runs with a joined topic, a new topic and a followed trend; return the ID of the second."""

        world = self.world
        world.posts("vang", 45)
        world.posts("vleague", 30)
        world.run()
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        run_id = str(uuid7())
        world.run(T + RUN, run_id=run_id)
        return run_id

    def test_repeating_each_step_changes_nothing(self) -> None:
        """Every step run twice in a row, and the whole run repeated, leave the same data."""

        world, run_id = self.world, self.history()
        expected = world.snapshot()
        world.run(T + RUN, run_id=run_id)
        self.assertEqual(world.snapshot(), expected)
        job = world.job(T + RUN)
        for step in world.handlers().values():
            step(job, world.context(run_id))
            step(job, world.context(run_id))
        self.assertEqual(world.snapshot(), expected)

    def test_cancelling_any_step_and_retrying_gives_the_same_result(self) -> None:
        """A step cancelled at each of its safe points leaves data the retry completes to the same result."""

        world, run_id = self.world, self.history()
        expected = world.snapshot()
        job = world.job(T + RUN)
        cancelled = 0
        for name in list(world.handlers()):
            for stop_at in range(1, 30):
                checks = iter(range(1, 1000))
                try:
                    world.handlers()[name](job, world.context(run_id, lambda checks=checks, stop_at=stop_at: next(checks) >= stop_at))
                except JobCancelled:
                    cancelled += 1
                    continue
                break
            world.run(T + RUN, run_id=run_id)
            self.assertEqual(world.snapshot(), expected, name)
        self.assertGreater(cancelled, 8)


if __name__ == "__main__":
    unittest.main()
