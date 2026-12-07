"""A trend is named by its topic, and the topic's name is locked once the trend takes it (v0.9.1 plan 3.17, 3.18)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from trend_processor.steps.analyze_topics import apply_name_lock
from trend_processor.steps.analyze_trends import (
    MAX_STORY_EVENTS,
    merge_story_events,
    topic_display_name,
    trend_name,
)

TOPIC_NAME = "Concert BIGBANG tại Hà Nội"
T1 = datetime(2026, 11, 3, 5, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 3, 11, tzinfo=timezone.utc)


class TopicDisplayNameTests(unittest.TestCase):
    """Which topic name a trend shows."""

    def test_user_rename_wins_over_llm_and_keywords(self) -> None:
        """A rename by a user beats the LLM name, which beats the keyword name."""

        topic = {"name_override": " BIGBANG Hà Nội ", "analysis": {"name": TOPIC_NAME}, "name": "bigbang, vé"}
        self.assertEqual(topic_display_name(topic), "BIGBANG Hà Nội")
        self.assertEqual(topic_display_name({**topic, "name_override": "  "}), TOPIC_NAME)
        self.assertEqual(topic_display_name({"analysis": {"name": None}, "name": "bigbang, vé"}), "bigbang, vé")

    def test_no_name_at_all(self) -> None:
        """A topic without any name gives None."""

        self.assertIsNone(topic_display_name({}))


class TrendNameTests(unittest.TestCase):
    """A trend takes its topic's name and locks the topic under it."""

    TOPIC = {"analysis": {"name": TOPIC_NAME}}
    OLD = {"_id": "trend-1", "title": "Concert BIGBANG Hà Nội bùng nổ với màn hát theo", "identity": {"title": "Concert BIGBANG"}}

    def test_new_trend_is_named_by_its_topic_and_locks_it(self) -> None:
        """At opening the trend takes the topic name, is marked as named, and the topic is locked."""

        self.assertEqual(trend_name({"_id": "trend-1", "title": "bigbang, vé"}, {"on_story": None}, self.TOPIC), (TOPIC_NAME, True, True))

    def test_locked_topic_names_the_trend(self) -> None:
        """Once the topic is locked, the trend shows the locked name whatever the latest LLM name says."""

        named = {**self.OLD, "title": "Bốn thí sinh vào chung kết Olympia", "name_locked_run_id": "run-1"}
        topic = {"name_lock": {"name": "Chung kết Đường lên đỉnh Olympia 2026"}, "analysis": {"name": "Anh Đức vô địch Olympia"}}
        self.assertEqual(trend_name(named, {"on_story": "ON_STORY"}, topic), ("Chung kết Đường lên đỉnh Olympia 2026", False, False))

    def test_trend_named_before_locking_locks_its_topic_under_the_trend_name(self) -> None:
        """A trend named before topics were locked keeps its name and locks the topic under it, so the names meet."""

        named = {**self.OLD, "title": "ECCO Việt Nam giải thể nhà máy Bàu Bàng", "name_locked_run_id": "run-1"}
        topic = {"analysis": {"name": "ECCO Việt Nam giải thể"}}
        self.assertEqual(trend_name(named, {"on_story": "ON_STORY"}, topic), ("ECCO Việt Nam giải thể nhà máy Bàu Bàng", False, True))

    def test_off_story_never_names_the_trend(self) -> None:
        """A drifted or absorbed analysis keeps the current name and locks nothing."""

        for verdict in ("DRIFTED", "ABSORBED"):
            with self.subTest(verdict=verdict):
                self.assertEqual(trend_name(self.OLD, {"on_story": verdict}, {"analysis": {"name": "Bé gái tử vong ở Sơn La"}}),
                                 (self.OLD["title"], False, False))

    def test_user_topic_rename_always_wins(self) -> None:
        """A user's topic rename names even a locked trend and topic."""

        named = {**self.OLD, "name_locked_run_id": "run-1"}
        topic = {**self.TOPIC, "name_lock": {"name": TOPIC_NAME}, "name_override": " BIGBANG Hà Nội "}
        self.assertEqual(trend_name(named, {"on_story": "DRIFTED"}, topic), ("BIGBANG Hà Nội", False, False))

    def test_missing_names_fall_back(self) -> None:
        """Without a topic name the current name stays; without any name the story name, then the ID, is used."""

        self.assertEqual(trend_name({**self.OLD}, {"on_story": "ON_STORY"}, {}), (self.OLD["title"], False, False))
        self.assertEqual(trend_name({**self.OLD, "title": None}, {"on_story": "DRIFTED"}, self.TOPIC), ("Concert BIGBANG", False, False))
        self.assertEqual(trend_name({"_id": "trend-9"}, {}, {}), ("trend-9", False, False))


class ApplyNameLockTests(unittest.TestCase):
    """ANALYZE_TOPICS keeps a locked name over the model's proposal."""

    def test_locked_topic_keeps_its_name_and_records_the_proposal(self) -> None:
        """The model's new name goes to `model_name`; `name` stays the locked one."""

        stored = apply_name_lock({"name": "Anh Đức vô địch Olympia"}, {"name_lock": {"name": "Chung kết Đường lên đỉnh Olympia 2026"}})
        self.assertEqual(stored["name"], "Chung kết Đường lên đỉnh Olympia 2026")
        self.assertEqual(stored["model_name"], "Anh Đức vô địch Olympia")

    def test_unlocked_topic_takes_the_model_name(self) -> None:
        """Without a lock (or with an empty one) nothing changes."""

        for topic in ({}, {"name_lock": None}, {"name_lock": {"name": "  "}}):
            with self.subTest(topic=topic):
                self.assertEqual(apply_name_lock({"name": "Halloween tại TP.HCM"}, topic), {"name": "Halloween tại TP.HCM"})


class MergeStoryEventsTests(unittest.TestCase):
    """Story events are appended across analyses, never rewritten."""

    FIRST = {"description_status": "OK", "on_story": None,
             "new_events": [{"date": "2026-11-02", "text": "ECCO thông báo giải thể nhà máy Bàu Bàng.", "major": True}]}

    def test_first_analysis_records_its_events(self) -> None:
        """Events of the first analysis are stored with the run and time they were first seen."""

        merged = merge_story_events(None, self.FIRST, run_id="run-1", evaluated_at=T1)
        self.assertEqual(merged, [{"date": "2026-11-02", "text": "ECCO thông báo giải thể nhà máy Bàu Bàng.", "major": True,
                                   "first_seen_run_id": "run-1", "first_seen_at": T1}])

    def test_later_analysis_appends_only_unknown_events(self) -> None:
        """A repeated event text is not added again; a new one is appended after the recorded ones."""

        existing = merge_story_events(None, self.FIRST, run_id="run-1", evaluated_at=T1)
        later = {"description_status": "OK", "on_story": "ON_STORY", "new_events": [
            {"date": "2026-11-02", "text": "ECCO thông báo giải thể nhà máy Bàu Bàng."},
            {"date": "2026-11-03", "text": "Ít nhất 12 doanh nghiệp đến tuyển dụng công nhân."}]}
        merged = merge_story_events(existing, later, run_id="run-2", evaluated_at=T2)
        self.assertEqual([event["text"] for event in merged],
                         ["ECCO thông báo giải thể nhà máy Bàu Bàng.", "Ít nhất 12 doanh nghiệp đến tuyển dụng công nhân."])
        self.assertEqual(merged[1]["first_seen_run_id"], "run-2")

    def test_retry_of_the_same_run_does_not_duplicate(self) -> None:
        """Running the same analysis twice in one run leaves one copy of its events."""

        once = merge_story_events(None, self.FIRST, run_id="run-1", evaluated_at=T1)
        self.assertIsNone(merge_story_events(once, self.FIRST, run_id="run-1", evaluated_at=T1))

    def test_off_story_or_incomplete_analysis_adds_nothing(self) -> None:
        """Events of another story, or of an analysis without content, are not recorded."""

        for stored in ({**self.FIRST, "on_story": "DRIFTED"}, {**self.FIRST, "on_story": "ABSORBED"},
                       {**self.FIRST, "description_status": "INCOMPLETE"}):
            with self.subTest(stored=stored):
                self.assertIsNone(merge_story_events(None, stored, run_id="run-1", evaluated_at=T1))

    def test_list_is_bounded_dropping_the_oldest(self) -> None:
        """At most `MAX_STORY_EVENTS` events stay, the newest ones."""

        existing = [{"date": None, "text": f"Sự kiện {index}", "first_seen_run_id": "run-0", "first_seen_at": T1}
                    for index in range(MAX_STORY_EVENTS)]
        merged = merge_story_events(existing, {"description_status": "OK", "on_story": "ON_STORY",
                                               "new_events": [{"date": None, "text": "Sự kiện mới"}]}, run_id="run-1", evaluated_at=T2)
        self.assertEqual(len(merged), MAX_STORY_EVENTS)
        self.assertEqual(merged[0]["text"], "Sự kiện 1")
        self.assertEqual(merged[-1]["text"], "Sự kiện mới")


if __name__ == "__main__":
    unittest.main()
