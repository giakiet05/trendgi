"""Topics and trends over several runs on a real MongoDB, including the cases that broke the old pipeline."""

from __future__ import annotations

import os
import unittest
from dataclasses import replace
from datetime import timedelta
from uuid import uuid7

from scenario import DAY, SOURCES, Scenario, T
from trend_processor.steps.base import JobCancelled
from trend_processor.storage.topic_checks import restore_checks

RUN = timedelta(hours=6)
# Small enough to divide the topics of these tests.
FACETS = {"min_topic_posts": 40, "posts_per_call": 10, "min_facet_posts": 5}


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
        # The three most popular posts of every platform, platforms by their best post; posts get as many likes as their place in the seed.
        sources = {row["_id"]: row["source"] for row in self.db["item_documents"].find({"_id": {"$in": [f"doc-{n:05d}" for n in range(1, 46)]}})}
        best = [sorted((document for document, held in sources.items() if held == source), reverse=True)[:3] for source in set(sources.values())]
        self.assertEqual([post["document_id"] for post in analysis["selected_posts"]], [document for held in sorted(best, reverse=True) for document in held])
        self.assertEqual(gold["engagement"]["posts_total"], 45)
        # 45 posts open a trend, 30 do not; both topics get their numbers.
        trend = world.trends(gold["_id"])[0]
        self.assertEqual((trend["status"], trend["posts_24h"], trend["open_reason"], trend["started_at"], trend["peak_posts"]),
                         ("EMERGING", 45, "confirmed", T, 45))
        self.assertEqual(world.trends(storm["_id"]), [])
        rows = {row["topic_id"]: row for row in self.db["topic_observations"].find()}
        self.assertEqual((rows[gold["_id"]]["trend_id"], rows[storm["_id"]]["opening"]["reason"]), (trend["_id"], "few_posts"))
        reasons = {row["decision"]["reason"] for row in self.db["run_clusters"].find({"decision.action": "DROPPED"})}
        self.assertEqual(reasons, {"ADVERTISING", "NOT_VIETNAMESE"})
        proposal = self.db["keyword_proposals"].find_one({"topic_id": gold["_id"]})
        self.assertEqual((proposal["status"], proposal["review"]["score"]), ("PENDING", 90))
        # Posts of dropped clusters belong to no topic.
        self.assertEqual(self.db["topic_assignments"].count_documents({}), 75)

    def test_engagement_ignores_reads_after_the_evaluation_time(self) -> None:
        """A run replayed later shows the interactions known at its own time, and later reads move no trend."""

        world = self.world
        world.posts("vang", 45)
        reads = list(self.db["item_observations"].find())
        self.db["item_observations"].insert_many([
            {**row, "_id": f"{row['_id']}-later", "collected_at": (T + RUN).isoformat().replace("+00:00", "Z"), "metrics": {"likes": 9000, "views": 9000}}
            for row in reads])
        world.run()
        topic = world.topic("vang")
        self.assertEqual((topic["engagement"]["interactions_total"], topic["engagement"]["views_total"]), (sum(range(45)), 4500))
        self.assertEqual(self.db["topic_observations"].find_one({"topic_id": topic["_id"]})["interactions"], sum(range(45)))
        self.assertEqual([(trend["status"], trend["posts_24h"]) for trend in world.trends(topic["_id"])], [("EMERGING", 45)])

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

    def test_no_post_is_read_twice_for_developments(self) -> None:
        """Later writings read only posts no earlier one read, next to the central ones, and a day never holds over five events."""

        world = self.world
        world.posts("vang", 45)
        for step in range(8):
            if step:
                world.posts("vang", 90 + 40 * step, at=T + step * RUN, spread_hours=5)
            world.run(T + step * RUN)
        topic = world.topic("vang")
        history = list(self.db["topic_analyses"].find({"topic_id": topic["_id"]}).sort("evaluated_at", 1))
        self.assertGreaterEqual(len(history), 6)
        read: set[str] = set()
        for row in history:
            again = set(row["read_document_ids"]) & read
            # Only central posts may come back, and only as background.
            self.assertLessEqual(len(again), 3)
            self.assertLessEqual(len(row["read_document_ids"]), 18)
            read |= set(row["read_document_ids"])
        self.assertEqual(len([event for event in topic["events"] if event["date"] == "2026-12-01"]), 5)
        self.assertEqual(topic["analysis"]["risk_reason"], "Ít tranh cãi.")

    def test_repeated_events_are_not_recorded(self) -> None:
        """An event the check calls a repeat is dropped; when the check is down, the topic is still written with all its events."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        world.model.repeats = {"Diễn biến 105"}
        world.posts("vang", 60, at=T + RUN, spread_hours=5)
        counts = world.run(T + RUN).counts("ANALYZE_TOPICS")
        self.assertEqual((counts["events_dropped"], counts["event_checks_failed"], counts["topics_analyzed"]), (1, 0, 1))
        self.assertEqual([event["text"] for event in world.topic("vang")["events"]], ["Diễn biến 45"])
        world.model.fail_filter = True
        world.posts("vang", 90, at=T + 2 * RUN, spread_hours=5)
        counts = world.run(T + 2 * RUN).counts("ANALYZE_TOPICS")
        self.assertEqual((counts["events_dropped"], counts["event_checks_failed"], counts["topics_failed"]), (0, 1, 0))
        self.assertEqual([event["text"] for event in world.topic("vang")["events"]], ["Diễn biến 45", "Diễn biến 195"])

    def test_a_run_respects_a_corrected_timeline(self) -> None:
        """The writer reads the user's version, the check also knows the recorded one, and a run changes no edit."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        topic = world.topic("vang")
        recorded = topic["events"][0]
        edits = [{"first_seen_run_id": recorded["first_seen_run_id"], "original_text": recorded["text"], "original_date": recorded["date"],
                  "original_major": recorded["major"], "date": recorded["date"], "text": "Đã sửa", "major": False, "deleted": False, "at": T}]
        self.db["topics"].update_one({"_id": topic["_id"]}, {"$set": {"event_edits": edits}})
        world.posts("vang", 60, at=T + RUN, spread_hours=5)
        world.run(T + RUN)
        self.assertEqual((world.model.written_from, world.model.checked_against), (["Đã sửa"], ["Đã sửa", "Diễn biến 45"]))
        after = world.topic("vang")
        self.assertEqual(([event["text"] for event in after["events"]], after["event_edits"]), (["Diễn biến 45", "Diễn biến 105"], edits))
        self.db["topics"].update_one({"_id": topic["_id"]}, {"$set": {"event_edits.0.deleted": True}})
        world.posts("vang", 90, at=T + 2 * RUN, spread_hours=5)
        world.run(T + 2 * RUN)
        self.assertEqual((world.model.written_from, world.model.checked_against), (["Diễn biến 105"], ["Diễn biến 105", "Diễn biến 45"]))
        self.assertEqual(world.topic("vang")["events"][0]["text"], "Diễn biến 45")

    def test_failed_picks_keep_the_posts_already_shown(self) -> None:
        """When picking is down, the topic is still written and keeps the posts of the last writing."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        shown = world.topic("vang")["analysis"]["selected_posts"]
        world.model.fail_picker = True
        world.posts("vang", 60, at=T + RUN, spread_hours=5)
        counts = world.run(T + RUN).counts("ANALYZE_TOPICS")
        self.assertEqual((counts["topics_analyzed"], counts["post_picks_failed"], counts["topics_failed"]), (1, 1, 0))
        self.assertEqual((len(shown) > 0, world.topic("vang")["analysis"]["selected_posts"]), (True, shown))

    def test_a_flawed_writing_is_written_again(self) -> None:
        """One flawed answer costs one more writing; a run that replays its attempts asks nothing again."""

        world = self.world
        world.posts("vang", 45)
        world.model.flawed_writings = 1
        run = world.run()
        counts = run.counts("ANALYZE_TOPICS")
        self.assertEqual((counts["topics_rewritten"], counts["topics_still_flawed"], world.model.calls["write"], world.model.calls["check"]), (1, 0, 2, 2))
        topic = world.topic("vang")
        self.assertNotIn("thiếu việc", topic["analysis"]["summary"])
        record = world.db["topic_analyses"].find_one({"topic_id": topic["_id"]})
        self.assertEqual((record["rewrites"], record["flaws"]), (1, []))

    def test_rewriting_stops_after_two(self) -> None:
        """A topic that stays flawed keeps its least flawed answer and never fails the run."""

        world = self.world
        world.posts("vang", 45)
        world.model.flawed_writings, world.model.few_actions = 3, 1
        counts = world.run().counts("ANALYZE_TOPICS")
        self.assertEqual((counts["topics_rewritten"], counts["topics_still_flawed"], counts["topics_analyzed"], world.model.calls["write"]), (1, 1, 1, 3))
        topic = world.topic("vang")
        self.assertEqual(len(topic["analysis"]["marketing"]["actions"]), 5)
        record = world.db["topic_analyses"].find_one({"topic_id": topic["_id"]})
        self.assertEqual((record["rewrites"], record["flaws"]), (2, ["MISSING_EVENT"]))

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
        self.assertEqual([trend["status"] for trend in trends], ["ENDED", "EMERGING"])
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
        self.assertEqual((row["posts"], row["posts_24h"], row["low_streak"], row["trend_status"]), (0, 0, 1, "FALLING"))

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
        """The run completes without content or trend; the next one writes the topic, checks it and opens the trend."""

        world = self.world
        world.posts("vang", 45)
        world.model.fail_writer = True
        outcome = world.run()
        self.assertEqual(outcome.counts("ANALYZE_TOPICS")["topics_failed"], 1)
        self.assertEqual((world.topic("vang")["matter"], len(world.trends(world.topic("vang")["_id"]))), (None, 0))
        world.model.fail_writer = False
        world.run(T + RUN)
        self.assertEqual((world.topic("vang")["matter"], len(world.trends(world.topic("vang")["_id"]))), ("Chuyện vang", 1))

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

    def test_a_topic_off_its_matter_is_taken_down(self) -> None:
        """A sound topic goes only after two bad runs in a row; its trend ends and the same posts never bring it back."""

        world = self.world
        world.posts("vang", 60)
        world.run()
        topic = world.topic("vang")
        world.on_matter(vang=0.2)
        writes = world.model.calls["write"]
        self.assertEqual(world.run(T + RUN).counts("REVIEW_TOPICS")["topics_watch"], 1)
        self.assertEqual(world.trends(topic["_id"])[0]["status"], "EMERGING")
        outcome = world.run(T + 2 * RUN)
        self.assertEqual((outcome.counts("REVIEW_TOPICS")["topics_removed"], world.model.calls["write"]), (1, writes))
        gone = self.db["topics"].find_one({"_id": topic["_id"]})
        self.assertEqual((gone["removed"]["reason"], gone["removed"]["into"], gone["lifecycle_status"], gone["name"]),
                         ("OFF_MATTER", None, "ARCHIVED", topic["name"]))
        trend = world.trends(topic["_id"])[0]
        self.assertEqual((trend["status"], trend["end_reason"], trend["ended_at"]), ("ENDED", "TOPIC_REMOVED", T + 2 * RUN))
        check = self.db["topic_checks"].find_one({"topic_id": topic["_id"], "run_id": outcome.run_id})
        self.assertEqual((check["signals"], check["outcome"], check["probabilities"]), (["PENDING", "SCHEDULED"], "REMOVED", {"ON_MATTER": 0.2}))
        match = world.run(T + 3 * RUN).counts("MATCH_TOPICS")
        self.assertEqual((match["topics_created"], match["topics_returned"]), (0, 1))
        self.assertEqual(world.topic("vang")["lifecycle_status"], "ARCHIVED")
        self.assertEqual(len(world.trends(topic["_id"])), 1)

    def test_a_mixed_topic_never_trends_and_comes_back_once_it_is_clean(self) -> None:
        """Binance: taken down in the run that made it, not made again from the same posts, and restored with its name."""

        world = self.world
        world.on_matter(vang=0.2)
        world.posts("vang", 60)
        born = world.run()
        topic = world.topic("vang")
        self.assertEqual((born.counts("ANALYZE_TOPICS")["topics_removed"], topic["removed"]["reason"], world.trends(topic["_id"])), (1, "OFF_MATTER", []))
        writes = world.model.calls["write"]
        again = world.run(T + RUN)
        self.assertEqual((again.counts("MATCH_TOPICS")["topics_created"], again.counts("REVIEW_TOPICS")["topics_removed"]), (0, 1))
        self.assertEqual((world.model.calls["write"], world.topic("vang")["_id"]), (writes, topic["_id"]))
        check = self.db["topic_checks"].find_one({"topic_id": topic["_id"], "run_id": again.run_id})
        self.assertEqual((check["signals"], check["outcome"]), (["RETURNED"], "REMOVED"))
        world.on_matter()
        world.posts("vang", 45, at=T + 2 * RUN, spread_hours=5)
        world.run(T + 2 * RUN)
        back = world.topic("vang")
        self.assertEqual((back["_id"], back["name"], back.get("removed"), back["lifecycle_status"]), (topic["_id"], topic["name"], None, "ACTIVE"))
        self.assertEqual([trend["started_at"] for trend in world.trends(back["_id"])], [T + 2 * RUN])

    def test_another_story_is_not_held_back_by_a_removed_one(self) -> None:
        """Only shared posts recall a topic: a new story of the same celebrity starts its own."""

        world = self.world
        world.on_matter(hauhoang_lyhon=0.2)
        world.posts("hauhoang-lyhon", 45)
        world.run()
        world.posts("hauhoang-phim", 45, at=T + RUN, spread_hours=5)
        match = world.run(T + RUN).counts("MATCH_TOPICS")
        self.assertEqual((match["topics_created"], match["topics_returned"]), (1, 1))
        self.assertEqual(len(world.trends(world.topic("hauhoang-phim")["_id"])), 1)

    def test_a_trend_waits_for_a_passed_check(self) -> None:
        """A topic big enough but only a third to half on its matter opens its trend in the first run it passes."""

        world = self.world
        world.on_matter(vang=0.4)
        world.posts("vang", 60)
        outcome = world.run()
        topic = world.topic("vang")
        row = self.db["topic_observations"].find_one({"topic_id": topic["_id"]})
        self.assertEqual((row["opening"]["reason"], outcome.counts("DETECT_TRENDS")["topics_not_passed"], world.trends(topic["_id"])), ("not_passed", 1, []))
        world.on_matter()
        world.run(T + RUN)
        self.assertEqual([trend["started_at"] for trend in world.trends(topic["_id"])], [T + RUN])

    def test_small_stories_are_found_in_the_leftovers(self) -> None:
        """Two stories under the cluster size become topics with trends, keep them in the next run, and leave the large topic as it was."""

        world = self.world
        world.posts("vang", 70)
        world.posts("bao", 45)
        world.posts("vleague", 45)
        # Same size, but spread over days: it could not open a trend, so nobody is asked about it.
        world.posts("u17", 45, spread_hours=150)
        settings = {"min_cluster_size": 60, "matching": {"regroup_leftovers": "on", "regroup_min_cluster_size": 40}}
        self.assertEqual(world.run(min_cluster_size=60, matching={"regroup_leftovers": "off"}, topic_namespace="off").counts("MATCH_TOPICS")["topics_created"], 1)
        outcome = world.run(**settings)
        counts = outcome.counts("MATCH_TOPICS")
        self.assertEqual((counts["regroup_clusters"], counts["regroup_asked"], counts["topics_created"]), (3, 2, 3))
        self.assertEqual((counts["regroup_created"], counts["regroup_joined"], counts["regroup_dropped"]), (2, 0, 0))
        self.assertGreaterEqual(counts["regroup_documents"], 135)
        for story in ("vang", "bao", "vleague"):
            self.assertEqual(len(world.trends(world.topic(story)["_id"])), 1, story)
        off = self.db["topics"].find_one({"namespace": "off"})
        self.assertEqual((world.topic("vang")["size"], world.topic("vang")["centroid"]), (off["size"], off["centroid"]))
        self.assertEqual(self.db["run_documents"].count_documents({"run_id": outcome.run_id, "regroup_label": {"$exists": True}}), 90)
        later = world.run(T + RUN, **settings).counts("MATCH_TOPICS")
        self.assertEqual((later["topics_created"], later["topics_matched"]), (0, 3))

    def test_leftovers_can_join_a_topic_born_in_the_same_run(self) -> None:
        """A cluster found in the leftovers continues the topic the first clustering just created, and that topic is not counted as an old one."""

        world = self.world
        world.model.one_story = {"vang", "bao"}
        posts = world.posts("vang", 70)
        # Both sit in one mixed cluster at first, which is dropped; the leftovers show them apart.
        posts += world.posts("bao", 45)
        world.posts("vleague", 45)
        settings = {"min_cluster_size": 60, "matching": {"regroup_leftovers": "on", "regroup_min_cluster_size": 40}}
        outcome = world.run(**settings)
        counts = outcome.counts("MATCH_TOPICS")
        self.assertEqual((counts["topics_created"], counts["clusters_joined"], counts["topics_matched"], counts["topics_returned"]), (2, 1, 0, 0))
        topic = world.topic("vang")
        self.assertEqual((topic["clusters"], len(world.trends(topic["_id"]))), (2, 1))
        placed = {row["document_id"]: row["topic_id"] for row in self.db["run_documents"].find({"run_id": outcome.run_id})}
        self.assertEqual({placed[document_id] for document_id in posts}, {topic["_id"]})
        later = world.run(T + RUN, **settings).counts("MATCH_TOPICS")
        self.assertEqual((later["topics_created"], later["topics_matched"]), (0, 2))

    def test_regrouping_can_be_repeated(self) -> None:
        """A second attempt of the run, and a series copying its clusters, start again from the first clustering only."""

        world = self.world
        world.settings = replace(world.settings, cluster_cache=True)
        world.posts("vang", 70)
        world.posts("bao", 45)
        world.posts("vleague", 45)
        world.posts("u17", 45, spread_hours=150)
        settings = {"min_cluster_size": 60, "matching": {"regroup_leftovers": "on", "regroup_min_cluster_size": 40}}
        run_id = world.run(**settings).run_id
        before = world.snapshot()
        world.run(run_id=run_id, **settings)
        self.assertEqual(world.snapshot(), before)
        world.handlers()["MATCH_TOPICS"](world.job(min_cluster_size=60, matching={"regroup_leftovers": "off"}), world.context(run_id))
        self.assertEqual(self.db["run_clusters"].count_documents({"run_id": run_id, "regrouped": True}), 0)
        self.assertEqual(self.db["run_documents"].count_documents({"run_id": run_id, "regroup_label": {"$exists": True}}), 0)
        copied = world.run(topic_namespace="b", **settings)
        self.assertEqual(copied.steps["CLUSTER_DOCUMENTS"].output, {"clusters_reused": True})
        self.assertEqual(copied.counts("MATCH_TOPICS")["topics_created"], 3)

    def test_a_series_reuses_the_clusters_of_another(self) -> None:
        """With the lab switch on, equal input copies clusters and labels; other parameters cluster again."""

        world = self.world
        world.settings = replace(world.settings, cluster_cache=True)
        world.posts("vang", 45)
        world.posts("bao", 45)
        first = world.run(topic_namespace="a")
        second = world.run(topic_namespace="b")
        self.assertEqual((first.steps["CLUSTER_DOCUMENTS"].output, second.steps["CLUSTER_DOCUMENTS"].output), ({}, {"clusters_reused": True}))
        self.assertEqual(first.counts("CLUSTER_DOCUMENTS"), second.counts("CLUSTER_DOCUMENTS"))

        def clusters(run_id: str) -> tuple[list, dict]:
            """Return the clusters without the decision and the label of every post."""

            rows = [{key: row[key] for key in ("label", "size", "centroid", "sample_document_ids", "sources", "identity_key")}
                    for row in self.db["run_clusters"].find({"run_id": run_id}).sort("label", 1)]
            return rows, {row["document_id"]: row["cluster_label"] for row in self.db["run_documents"].find({"run_id": run_id})}

        self.assertEqual(clusters(first.run_id), clusters(second.run_id))
        self.assertEqual(world.run(topic_namespace="c", min_samples=3).steps["CLUSTER_DOCUMENTS"].output, {})

    def test_a_doubtful_topic_is_asked_again(self) -> None:
        """An unsure answer and a failed call keep everything as it is until a later run gets a clear answer."""

        world = self.world
        world.posts("vang", 60)
        world.run()
        world.on_matter(vang=0.5)
        self.assertEqual(world.run(T + RUN).counts("REVIEW_TOPICS")["topics_watch"], 1)
        self.assertEqual(world.topic("vang")["check"]["outcome"], "WATCH")
        world.model.fail_inspector = True
        world.posts("vang", 5, at=T + 2 * RUN, spread_hours=1)
        self.assertEqual(world.run(T + 2 * RUN).counts("REVIEW_TOPICS")["topics_check_failed"], 1)
        world.model.fail_inspector = False
        world.on_matter()
        world.posts("vang", 5, at=T + 3 * RUN, spread_hours=1)
        self.assertEqual(world.run(T + 3 * RUN).counts("REVIEW_TOPICS")["topics_kept"], 1)
        self.assertEqual(world.run(T + 4 * RUN).counts("REVIEW_TOPICS")["topics_checked"], 1)
        self.assertEqual(world.run(T + 5 * RUN, review={"recheck_runs": 8}).counts("REVIEW_TOPICS")["topics_checked"], 0)
        self.assertEqual([trend["status"] for trend in world.trends(world.topic("vang")["_id"])], ["FALLING"])

    def test_duplicates_are_merged_into_the_older_topic(self) -> None:
        """Both have an open trend: the earlier trend survives on the older topic, with the posts of both."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        old = world.topic("vang")
        world.posts("vang-ban2", 42, at=T + RUN, spread_hours=5)
        # Nothing would compare the two, so the young topic opens at once.
        world.run(T + RUN, review={"merge_duplicates": "off"})
        young = world.topic("vang-ban2")
        self.assertEqual(len(world.trends(young["_id"])), 1)
        outcome = world.run(T + 2 * RUN)
        self.assertEqual((outcome.counts("REVIEW_TOPICS")["pairs_merged"], outcome.counts("ANALYZE_TOPICS")["topics_reused"]), (1, 0))
        kept, gone = (self.db["topics"].find_one({"_id": topic["_id"]}) for topic in (old, young))
        self.assertEqual((kept["size"], kept["name"], kept.get("removed")), (87, old["name"], None))
        self.assertEqual((gone["removed"]["into"], gone["lifecycle_status"]), (old["_id"], "ARCHIVED"))
        survivor, ended = world.trends(old["_id"])[0], world.trends(young["_id"])[0]
        self.assertEqual((survivor["status"], survivor["posts_24h"], survivor["started_at"]), ("EMERGING", 68, T))
        self.assertEqual((ended["status"], ended["end_reason"], ended["merged_into"]), ("ENDED", "TOPIC_MERGED", survivor["_id"]))
        self.assertEqual(self.db["topic_assignments"].count_documents({"topic_id": old["_id"], "moved_from": young["_id"]}), 42)
        # The next run continues the merged topic from both clusters and has nothing left to compare.
        after = world.run(T + 3 * RUN)
        self.assertEqual((after.counts("REVIEW_TOPICS")["pairs_compared"], after.counts("MATCH_TOPICS")["topics_matched"]), (0, 1))

    def test_a_new_topic_alike_an_older_one_waits_for_the_comparison(self) -> None:
        """A duplicate never opens a trend; a different story of the same celebrity opens one run later, an unrelated one at once."""

        world = self.world
        world.posts("vang", 45)
        world.posts("hauhoang-lyhon", 45)
        world.run()
        world.posts("vang-ban2", 45, at=T + RUN, spread_hours=5)
        world.posts("hauhoang-phim", 45, at=T + RUN, spread_hours=5)
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        run_id = str(uuid7())
        outcome = world.run(T + RUN, run_id=run_id)
        twin, film, storm = (world.topic(story)["_id"] for story in ("vang-ban2", "hauhoang-phim", "bao"))
        reasons = {row["topic_id"]: row["opening"]["reason"] for row in self.db["topic_observations"].find({"run_id": run_id, "opening": {"$ne": None}})}
        self.assertEqual((reasons[twin], reasons[film], reasons[storm]), ("not_compared", "not_compared", "confirmed"))
        self.assertEqual(outcome.counts("DETECT_TRENDS")["topics_not_compared"], 2)
        review = world.run(T + 2 * RUN).counts("REVIEW_TOPICS")
        self.assertEqual((review["pairs_merged"], review["pairs_different"]), (1, 1))
        self.assertEqual([[trend["started_at"] for trend in world.trends(topic)] for topic in (twin, film, storm)], [[], [T + 2 * RUN], [T + RUN]])

    def test_the_trend_of_a_younger_topic_survives_a_merge(self) -> None:
        """Only the younger topic is trending: its trend moves over and keeps its age and peak."""

        world = self.world
        world.posts("vang", 30)
        world.posts("vang-ban2", 45, at=T)
        world.run()
        # Creation order decides who stays; make the quiet one older.
        self.db["topics"].update_one({"_id": world.topic("vang")["_id"]}, {"$set": {"created_at": T - RUN}})
        quiet, hot = world.topic("vang"), world.topic("vang-ban2")
        trend = world.trends(hot["_id"])[0]
        world.run(T + RUN)
        moved = world.trends(quiet["_id"])
        self.assertEqual([(row["_id"], row["started_at"], row["moved_from"]) for row in moved], [(trend["_id"], T, hot["_id"])])
        world.run(T + 2 * RUN)
        rows = list(self.db["topic_observations"].find({"trend_id": trend["_id"]}).sort("observed_at", 1))
        self.assertEqual([row["topic_id"] for row in rows], [hot["_id"], quiet["_id"], quiet["_id"]])

    def test_different_stories_are_compared_once(self) -> None:
        """Two scandals of one celebrity are alike, but once told apart they are not compared again."""

        world = self.world
        world.posts("hauhoang-lyhon", 45)
        world.posts("hauhoang-phim", 45)
        world.posts("bao", 45)
        world.run()
        self.assertEqual(world.run(T + RUN).counts("REVIEW_TOPICS")["pairs_different"], 1)
        self.assertEqual(world.run(T + 2 * RUN).counts("REVIEW_TOPICS")["pairs_compared"], 0)

    def test_topics_a_user_decided_on_are_left_alone(self) -> None:
        """A renamed topic is neither taken down nor merged, whatever the model would say."""

        world = self.world
        world.posts("vang", 45)
        world.posts("vang-ban2", 45)
        world.run()
        self.db["topics"].update_one({"_id": world.topic("vang")["_id"]}, {"$set": {"name_override": "Tên người đặt"}})
        world.on_matter(vang=0.1)
        review = world.run(T + RUN).counts("REVIEW_TOPICS")
        self.assertEqual((review["topics_checked"], review["topics_removed"], review["pairs_compared"]), (1, 0, 0))
        self.assertEqual(self.db["topics"].count_documents({"removed": {"$ne": None}}), 0)

    def test_the_wider_topic_survives_a_merge_even_when_younger(self) -> None:
        """An event that turns up after one of its parts takes the part in: its posts, trend and developments move over."""

        world = self.world
        world.model.parts = {"vang-sjc": "vang"}
        world.posts("vang-sjc", 45)
        world.run()
        part = world.topic("vang-sjc")
        trend = world.trends(part["_id"])[0]
        world.posts("vang", 45, at=T + RUN, spread_hours=5)
        world.run(T + RUN, review={"merge_duplicates": "off"})
        whole = world.topic("vang")
        outcome = world.run(T + 2 * RUN)
        self.assertEqual(outcome.counts("REVIEW_TOPICS")["pairs_merged"], 1)
        kept, gone = (self.db["topics"].find_one({"_id": topic["_id"]}) for topic in (whole, part))
        self.assertEqual((kept.get("removed"), kept["name"], kept["size"], gone["removed"]["into"]), (None, whole["name"], 90, whole["_id"]))
        self.assertEqual(self.db["topic_assignments"].count_documents({"topic_id": whole["_id"], "moved_from": part["_id"]}), 45)
        moved = next(row for row in world.trends(whole["_id"]) if row["status"] != "ENDED")
        self.assertEqual((moved["_id"], moved["started_at"], world.trends(part["_id"])), (trend["_id"], T, []))
        self.assertTrue({event["text"] for event in part["events"]} <= {event["text"] for event in kept["events"]})
        check = self.db["topic_checks"].find_one({"kind": "PAIR", "outcome": "MERGED"})
        self.assertEqual((check["topic_id"], check["other_topic_id"], check["probabilities"]["SECOND_IN_FIRST"]), (whole["_id"], part["_id"], 0.95))

    def test_a_topic_takes_in_several_parts_in_one_run(self) -> None:
        """Every part ends up in the one event with all its posts, and taking the run back returns each of them."""

        world, names = self.world, ("vang-ban2", "vang-sjc", "vang-cuoi")
        world.model.parts = dict.fromkeys(names, "vang")
        for story in ("vang", *names):
            world.posts(story, 40)
        world.run()
        topics = {story: world.topic(story) for story in ("vang", *names)}
        before = world.snapshot()
        run_id = str(uuid7())
        outcome = world.run(T + RUN, run_id=run_id, until="MATCH_TOPICS")
        matched = world.snapshot()
        world.handlers()["REVIEW_TOPICS"](world.job(T + RUN), world.context(run_id))
        kept = self.db["topics"].find_one({"_id": topics["vang"]["_id"]})
        self.assertEqual((kept["size"], self.db["topic_assignments"].count_documents({"topic_id": kept["_id"]})), (160, 160))
        self.assertEqual({self.db["topics"].find_one({"_id": topics[story]["_id"]})["removed"]["into"] for story in names}, {kept["_id"]})
        restore_checks(self.db, run_id)
        self.assertEqual({name: world.snapshot()[name] for name in ("topics", "topic_assignments", "trends")},
                         {name: matched[name] for name in ("topics", "topic_assignments", "trends")})
        self.assertEqual((outcome.counts("MATCH_TOPICS")["topics_matched"], len(before["topics"])), (4, 4))

    def test_merged_names_help_the_next_match(self) -> None:
        """The judge reads the names a topic took in, and stops reading them once the merge is taken back."""

        world = self.world
        world.posts("vang", 45)
        world.posts("vang-ban2", 45)
        world.run()
        young = world.topic("vang-ban2")
        run_id = str(uuid7())
        world.run(T + RUN, run_id=run_id)
        old = world.topic("vang")["_id"] if world.topic("vang").get("removed") is None else young["_id"]
        gone = self.db["topics"].find_one({"removed.into": old})
        world.run(T + 2 * RUN)
        self.assertEqual(world.model.merged_read, {old: [gone["name"]]})
        self.db["topics"].update_one({"_id": gone["_id"]}, {"$unset": {"removed": ""}})
        world.run(T + 3 * RUN)
        self.assertEqual(world.model.merged_read, {})

    def test_a_cluster_stays_with_the_topic_its_posts_came_from(self) -> None:
        """A doubtful judge does not turn known posts into a second topic; new posts still make one."""

        world = self.world
        world.posts("vang", 60)
        world.run()
        topic = world.topic("vang")
        self.db["llm_analysis_cache"].delete_many({"kind": "cluster"})
        world.model.recognise = False
        world.model.doubt = 0.5
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        run_id = str(uuid7())
        outcome = world.run(T + RUN, run_id=run_id)
        self.assertEqual((outcome.counts("MATCH_TOPICS")["clusters_sticky"], world.topic("vang")["_id"]), (1, topic["_id"]))
        decision = self.db["run_clusters"].find_one({"run_id": run_id, "decision.topic_id": topic["_id"]})["decision"]
        self.assertEqual((decision["action"], decision["reason"]), ("JOINED", "STICKY"))
        self.assertNotEqual(world.topic("bao")["_id"], topic["_id"])

    def test_a_new_wording_asks_different_pairs_once_more(self) -> None:
        """An answer to an earlier version of the question, or without one, does not count; the new one does."""

        world = self.world
        world.posts("hauhoang-lyhon", 45)
        world.posts("hauhoang-phim", 45)
        world.posts("bao", 45)
        world.run()
        world.run(T + RUN)
        self.db["topic_checks"].update_many({"kind": "PAIR"}, {"$unset": {"prompt_version": ""}})
        self.assertEqual(world.run(T + 2 * RUN).counts("REVIEW_TOPICS")["pairs_different"], 1)
        self.assertEqual(world.run(T + 3 * RUN).counts("REVIEW_TOPICS")["pairs_compared"], 0)

    def alive(self) -> list[dict]:
        """Return the topics with an identity that were not merged or taken down."""

        return list(self.db["topics"].find({"removed": None, "matter": {"$ne": None}}).sort("_id", 1))

    def test_new_topics_with_one_name_become_one_at_once(self) -> None:
        """The same name merges without a question, in the run that named both, with all posts and one trend."""

        world = self.world
        world.model.titles = {"vang": "Giá vàng", "bao": "giá  Vàng"}
        world.posts("vang", 45)
        world.posts("bao", 45)
        counts = world.run().counts("ANALYZE_TOPICS")
        self.assertEqual((counts["name_pairs_compared"], counts["name_pairs_merged"], world.model.calls["same"]), (1, 1, 0))
        [kept] = self.alive()
        self.assertEqual((kept["size"], self.db["topic_assignments"].count_documents({"topic_id": kept["_id"]})), (90, 90))
        self.assertEqual([trend["status"] for trend in self.db["trends"].find()], ["EMERGING"])
        check = self.db["topic_checks"].find_one({"kind": "NAME"})
        self.assertEqual((check["outcome"], check["signals"], check["probabilities"]), ("MERGED", ["IDENTICAL_NAME"], {}))
        # The cluster judge knows the merged story from now on. Nothing new is named, so the names are not read again.
        world.model.one_story = {"vang", "bao"}
        self.assertEqual((world.run(T + RUN).counts("ANALYZE_TOPICS")["names_searched"], world.model.calls["search"]), (0, 1))

    def test_a_new_topic_joins_an_older_one_of_its_name(self) -> None:
        """The older topic keeps its place and the only open trend, although the search also returned numbers that do not exist."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        old, trend = world.topic("vang")["_id"], self.db["trends"].find_one()["_id"]
        world.model.one_name, world.model.bad_numbers = [{"vang", "bao"}], True
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        counts = world.run(T + RUN).counts("ANALYZE_TOPICS")
        self.assertEqual((counts["name_pairs_merged"], [topic["_id"] for topic in self.alive()]), (1, [old]))
        self.assertEqual([row["_id"] for row in self.db["trends"].find({"status": {"$ne": "ENDED"}})], [trend])

    def test_a_group_of_names_ends_in_the_widest_topic(self) -> None:
        """Four topics of one run end in one, without chains; the widest stays although it was born last."""

        world, parts = self.world, ("vang", "bao", "vleague")
        world.posts("vang", 45)
        world.run()
        world.model.one_name, world.model.parts = [{*parts, "u17"}], dict.fromkeys(parts, "u17")
        for story in ("bao", "vleague", "u17"):
            world.posts(story, 45, at=T + RUN, spread_hours=5)
        counts = world.run(T + RUN).counts("ANALYZE_TOPICS")
        [kept] = self.alive()
        self.assertEqual((counts["name_pairs_merged"], kept["subject"]), (3, "u17"))
        self.assertEqual({row["removed"]["into"] for row in self.db["topics"].find({"removed": {"$ne": None}})}, {kept["_id"]})
        self.assertEqual(self.db["topic_assignments"].count_documents({"topic_id": kept["_id"]}), 180)

    def test_names_of_different_stories_are_asked_about_once(self) -> None:
        """A pair told apart stays apart and is not asked about again, even when another topic is new."""

        world = self.world
        world.model.one_name, world.model.doubt = [{"vang", "bao"}], 0.0
        world.posts("vang", 45)
        world.posts("bao", 45)
        world.run()
        self.assertEqual((len(self.alive()), world.model.calls["same"]), (2, 1))
        world.posts("vleague", 45, at=T + RUN, spread_hours=5)
        world.run(T + RUN)
        self.assertEqual((len(self.alive()), world.model.calls["same"], world.model.calls["search"]), (3, 1, 2))

    def test_a_narrow_matter_is_written_again(self) -> None:
        """The matter changes and the name stays; one that is still narrow is kept and counted."""

        for never, still in ((False, 0), (True, 1)):
            with self.subTest(never=never):
                world = self.world
                namespace = f"never-{never}"
                world.model.narrow, world.model.never_wide = {"vang"}, never
                if not never:
                    world.posts("vang", 45)
                self.db["llm_analysis_cache"].delete_many({})
                counts = world.run(topic_namespace=namespace).counts("ANALYZE_TOPICS")
                topic = self.db["topics"].find_one({"namespace": namespace, "subject": "vang"})
                self.assertEqual((topic["matter"], topic["name"]), ("Rộng vang", "Tên vang (45)"))
                self.assertEqual((counts["matters_widened"], counts["matters_still_narrow"]), (1, still))

    def test_a_merge_widens_the_matter_and_can_be_taken_back(self) -> None:
        """The surviving matter is compared with both names; repeating or taking back the run returns the old one."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        world.model.one_name, world.model.narrow = [{"vang", "bao"}], {"vang"}
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        run_id = str(uuid7())
        world.run(T + RUN, run_id=run_id)
        [kept] = self.alive()
        self.assertEqual((kept["matter"], world.model.compared_names[-1]), ("Rộng vang", "Tên vang (45); Tên bao (45)"))
        expected = world.snapshot()
        world.run(T + RUN, run_id=run_id)
        self.assertEqual(world.snapshot(), expected)
        for name in ("ANALYZE_TOPICS", "DETECT_TRENDS", "UPDATE_TRENDS"):
            world.handlers()[name](world.job(T + RUN), world.context(run_id))
        self.assertEqual(world.snapshot(), expected)
        restore_checks(self.db, run_id)
        self.assertEqual(sorted(topic["matter"] for topic in self.alive()), ["Chuyện bao", "Chuyện vang"])

    def test_names_a_user_decided_on_are_only_reported(self) -> None:
        """A renamed topic is neither merged nor rewritten; the suspicion is recorded for the admin."""

        world = self.world
        world.posts("vang", 45)
        world.run()
        self.db["topics"].update_one({"subject": "vang"}, {"$set": {"name_override": "Tên bao (45)"}})
        world.model.narrow = {"vang"}
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        counts = world.run(T + RUN).counts("ANALYZE_TOPICS")
        self.assertEqual((counts["name_pairs_held"], counts["name_pairs_merged"], len(self.alive())), (1, 0, 2))
        self.assertEqual(self.db["topic_checks"].find_one({"kind": "NAME"})["outcome"], "HELD")
        self.assertEqual(world.topic("vang")["matter"], "Chuyện vang")

    def test_failed_name_calls_are_repeated_by_the_next_run(self) -> None:
        """The run ends without them, and the same topics are compared once the provider is back."""

        for failing, counter in (("search", "name_searches_failed"), ("same", "name_pairs_failed")):
            with self.subTest(failing=failing):
                world = self.world
                self.db.client.drop_database(self.db.name)
                world.crawled.clear()
                world.model.one_name, world.model.fail_names = [{"vang", "bao"}], {failing, "covers"}
                world.posts("vang", 45)
                world.posts("bao", 45)
                counts = world.run().counts("ANALYZE_TOPICS")
                self.assertEqual((counts[counter], counts["matter_fits_failed"], len(self.alive())), (1, 2, 2))
                world.model.fail_names = set()
                self.assertEqual(world.run(T + RUN, review={"merge_duplicates": "off"}).counts("ANALYZE_TOPICS")["name_pairs_merged"], 1)

    def test_the_name_check_can_be_switched_off(self) -> None:
        """Without it two topics may carry one name."""

        world = self.world
        world.model.titles = {"vang": "Giá vàng", "bao": "Giá vàng"}
        world.posts("vang", 45)
        world.posts("bao", 45)
        world.run(review={"merge_same_names": "off"})
        self.assertEqual((len(self.alive()), world.model.calls["search"]), (2, 0))

    def facet_sum(self, topic: dict) -> int:
        """Return the posts of a topic by its facet numbers, after checking that no post carries a facet of another topic."""

        rows = list(self.db["topic_assignments"].find({"topic_id": topic["_id"]}))
        known = {facet["id"] for facet in topic["facets"]} | {f"{topic['_id']}:OTHER", f"{topic['_id']}:OFF_TOPIC"}
        self.assertLessEqual({row.get("facet_id") for row in rows}, known)
        state = topic["facets_state"]
        total = sum(facet["size"] for facet in topic["facets"]) + topic["facets_other_size"] + state["off_topic_size"] + state["unsorted_size"]
        self.assertEqual(total, len(rows))
        return total

    def test_a_large_topic_is_divided_once(self) -> None:
        """Every post is counted once, a third part is added for the posts that fit none, and later runs only sort new posts."""

        world = self.world
        world.posts("vang", 60)
        world.posts("bao", 30)
        counts = world.run(facets=FACETS).counts("ANALYZE_TOPICS")
        topic = world.topic("vang")
        self.assertEqual((self.facet_sum(topic), counts["facet_topics"], counts["facet_calls_failed"], counts.get("facets_failed", 0)), (60, 1, 0, 0))
        self.assertEqual([(facet["name"], facet["summary"]) for facet in topic["facets"]],
                         [("Phần một", "Chuyện của Phần một"), ("Phần hai", "Chuyện của Phần hai"), ("Phần ba", "Chuyện của Phần ba")])
        self.assertAlmostEqual(sum(facet["share"] for facet in topic["facets"]), 1, places=2)
        self.assertEqual((topic["facets_other_size"], topic["facets_state"]["off_topic_size"]), (0, 3))
        self.assertTrue(all(1 <= len(facet["representative_document_ids"]) <= 3 and facet["new_24h"] == facet["size"] for facet in topic["facets"]))
        self.assertNotIn("facets", world.topic("bao"))
        calls = world.model.calls.copy()
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        later = world.run(T + RUN, facets=FACETS).counts("ANALYZE_TOPICS")
        after = world.topic("vang")
        self.assertEqual((self.facet_sum(after), later["facet_posts_sorted"]), (80, 20))
        self.assertEqual((world.model.calls["plan"], world.model.calls["sort"] - calls["sort"]), (calls["plan"], 2))
        self.assertEqual([(facet["id"], facet["name"], facet["description"]) for facet in after["facets"]],
                         [(facet["id"], facet["name"], facet["description"]) for facet in topic["facets"]])

    def test_facets_after_a_merge(self) -> None:
        """Posts that come from another topic are sorted again, and taking the merge back leaves none with a foreign facet."""

        world = self.world
        world.posts("vang", 45)
        world.run(facets=FACETS)
        old = world.topic("vang")["_id"]
        world.posts("vang-ban2", 45, at=T + RUN, spread_hours=5)
        world.run(T + RUN, facets=FACETS, review={"merge_duplicates": "off"})
        self.assertEqual([self.facet_sum(world.topic(story)) for story in ("vang", "vang-ban2")], [45, 45])
        run_id = str(uuid7())
        world.run(T + 2 * RUN, run_id=run_id, facets=FACETS)
        self.assertEqual(self.facet_sum(self.db["topics"].find_one({"_id": old})), 90)
        merge = self.db["topic_checks"].find_one({"run_id": run_id, "outcome": "MERGED"})
        restore_checks(self.db, run_id)
        world.run(T + 3 * RUN, facets=FACETS, review={"merge_duplicates": "off"})
        self.assertEqual([self.facet_sum(self.db["topics"].find_one({"_id": merge[key]})) for key in ("topic_id", "other_topic_id")], [45, 45])

    def test_a_single_incident_is_not_divided_or_asked_every_run(self) -> None:
        """An incident is asked about once, and again only when the topic doubled."""

        world = self.world
        world.model.same_field = True
        world.posts("vang", 50)
        world.run(facets=FACETS)
        self.assertEqual((world.topic("vang")["facets"], world.model.calls["plan"], world.model.calls["sort"]), ([], 3, 0))
        self.assertEqual(world.topic("vang")["facets_state"]["kind"], "INCIDENT")
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        world.run(T + RUN, facets=FACETS)
        self.assertEqual(world.model.calls["plan"], 3)
        self.assertEqual(world.topic("vang")["facets_state"]["kind"], "INCIDENT")
        world.posts("vang", 30, at=T + 2 * RUN, spread_hours=5)
        world.run(T + 2 * RUN, facets=FACETS)
        self.assertEqual(world.model.calls["plan"], 6)

    def test_failed_facet_calls_keep_what_is_there(self) -> None:
        """The run finishes, the facets stay, and the posts that could not be sorted are sorted by the next run."""

        world = self.world
        world.posts("vang", 60)
        world.run(facets=FACETS)
        before = world.topic("vang")
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        world.model.fail_facets = {"plan", "sort", "summary"}
        outcome = world.run(T + RUN, facets=FACETS)
        during = world.topic("vang")
        self.assertEqual((outcome.counts("ANALYZE_TOPICS")["facet_calls_failed"], outcome.counts("UPDATE_TRENDS") is not None), (2, True))
        self.assertEqual([(facet["id"], facet["size"], facet["summary"]) for facet in during["facets"]],
                         [(facet["id"], facet["size"], facet["summary"]) for facet in before["facets"]])
        self.assertEqual(during["facets_state"]["unsorted_size"], 20)
        world.model.fail_facets = set()
        world.run(T + 2 * RUN, facets=FACETS)
        self.assertEqual((self.facet_sum(world.topic("vang")), world.topic("vang")["facets_state"]["unsorted_size"]), (80, 0))

    def test_failed_planning_is_told_apart_and_asked_again(self) -> None:
        """A topic nobody could divide says so, and the next run settles it."""

        world = self.world
        world.posts("vang", 60)
        world.model.fail_facets = {"plan"}
        world.run(facets=FACETS)
        self.assertEqual((world.topic("vang")["facets"], world.topic("vang")["facets_state"]["kind"]), ([], "UNANSWERED"))
        world.model.fail_facets = set()
        world.run(T + RUN, facets=FACETS)
        self.assertEqual((len(world.topic("vang")["facets"]), world.topic("vang")["facets_state"]["kind"]), (3, "EVENT"))

    def test_facets_can_be_switched_off(self) -> None:
        """Nothing is asked, and facets made earlier stay as they were."""

        world = self.world
        world.posts("vang", 60)
        world.run(facets=FACETS)
        before, calls = world.topic("vang")["facets"], world.model.calls["sort"]
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        world.run(T + RUN, facets={**FACETS, "enabled": "off"})
        self.assertEqual((world.topic("vang")["facets"], world.model.calls["sort"]), (before, calls))

    def history(self) -> str:
        """Build two runs with every kind of change: joined, new, merged, taken down, back and gone again, back for good.

        Returns:
            ID of the second run.
        """

        world = self.world
        world.posts("vang", 45)
        world.posts("vang-ban2", 42)
        world.posts("vleague", 45)
        world.posts("u17", 45)
        world.posts("hauhoang-lyhon", 45)
        world.on_matter(vleague=0.4, u17=0.2, hauhoang_lyhon=0.2)
        world.run(facets=FACETS)
        world.on_matter(vleague=0.2, u17=0.2)
        world.posts("vang", 20, at=T + RUN, spread_hours=5)
        world.posts("bao", 45, at=T + RUN, spread_hours=5)
        run_id = str(uuid7())
        world.run(T + RUN, run_id=run_id, facets=FACETS)
        self.assertEqual(self.db["topics"].count_documents({"removed": None, "facets.0": {"$exists": True}}), 3)
        return run_id

    def test_repeating_each_step_changes_nothing(self) -> None:
        """Every step run twice in a row, and the whole run repeated, leave the same data."""

        world, run_id = self.world, self.history()
        expected = world.snapshot()
        self.assertEqual({row["outcome"] for row in expected["topic_checks"].values() if row["run_id"] == run_id}, {"KEPT", "REMOVED", "MERGED"})
        world.run(T + RUN, run_id=run_id, facets=FACETS)
        self.assertEqual(world.snapshot(), expected)
        job = world.job(T + RUN, facets=FACETS)
        for step in world.handlers().values():
            step(job, world.context(run_id))
            step(job, world.context(run_id))
        self.assertEqual(world.snapshot(), expected)

    def test_cancelling_any_step_and_retrying_gives_the_same_result(self) -> None:
        """A step cancelled at each of its safe points leaves data the retry completes to the same result."""

        world, run_id = self.world, self.history()
        expected = world.snapshot()
        job = world.job(T + RUN, facets=FACETS)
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
            world.run(T + RUN, run_id=run_id, facets=FACETS)
            self.assertEqual(world.snapshot(), expected, name)
        self.assertGreater(cancelled, 8)


if __name__ == "__main__":
    unittest.main()
