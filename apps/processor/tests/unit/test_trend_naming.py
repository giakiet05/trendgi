"""A trend is named by its topic once and keeps that name (v0.9.1 plan 3.17, option A)."""

from __future__ import annotations

import unittest

from trend_processor.steps.analyze_trends import topic_display_name, trend_name

TOPIC_NAME = "Concert BIGBANG tại Hà Nội"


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
    """A trend takes its topic's name once, then keeps it."""

    TOPIC = {"analysis": {"name": TOPIC_NAME}}
    OLD = {"_id": "trend-1", "title": "Concert BIGBANG Hà Nội bùng nổ với màn hát theo", "identity": {"title": "Concert BIGBANG"}}

    def test_new_trend_is_named_by_its_topic(self) -> None:
        """At opening the trend takes the topic name and is marked as named."""

        self.assertEqual(trend_name({"_id": "trend-1", "title": "bigbang, vé"}, {"on_story": None}, self.TOPIC), (TOPIC_NAME, True))

    def test_older_trend_is_renamed_once(self) -> None:
        """A trend named by an LLM headline takes its topic name at its first on-story analysis after the upgrade."""

        self.assertEqual(trend_name(self.OLD, {"on_story": "ON_STORY"}, self.TOPIC), (TOPIC_NAME, True))

    def test_named_trend_keeps_its_name_when_the_topic_moves_on(self) -> None:
        """Once named, later topic renames (later developments) do not rename the trend."""

        named = {**self.OLD, "title": "iPhone Duo mở bán tại Việt Nam", "name_locked_run_id": "run-1"}
        topic = {"analysis": {"name": "iPhone Duo gặp lỗi màn hình"}}
        self.assertEqual(trend_name(named, {"on_story": "ON_STORY"}, topic), ("iPhone Duo mở bán tại Việt Nam", False))

    def test_off_story_never_names_the_trend(self) -> None:
        """A drifted or absorbed analysis keeps the current name and leaves the trend unnamed for a later analysis."""

        for verdict in ("DRIFTED", "ABSORBED"):
            with self.subTest(verdict=verdict):
                self.assertEqual(trend_name(self.OLD, {"on_story": verdict}, {"analysis": {"name": "Bé gái tử vong ở Sơn La"}}),
                                 (self.OLD["title"], False))

    def test_user_topic_rename_always_wins(self) -> None:
        """A user's topic rename names even a locked trend."""

        named = {**self.OLD, "name_locked_run_id": "run-1"}
        self.assertEqual(trend_name(named, {"on_story": "DRIFTED"}, {**self.TOPIC, "name_override": " BIGBANG Hà Nội "}),
                         ("BIGBANG Hà Nội", False))

    def test_missing_names_fall_back(self) -> None:
        """Without a topic name the current name stays; without any name the story name, then the ID, is used."""

        self.assertEqual(trend_name(self.OLD, {"on_story": "ON_STORY"}, {}), (self.OLD["title"], False))
        self.assertEqual(trend_name({**self.OLD, "title": None}, {"on_story": "DRIFTED"}, self.TOPIC), ("Concert BIGBANG", False))
        self.assertEqual(trend_name({"_id": "trend-9"}, {}, {}), ("trend-9", False))


if __name__ == "__main__":
    unittest.main()
