"""Tests of the offline ranking and of removing a topic's best post."""

from __future__ import annotations

import unittest

from compare import without_best_post
from ranking import Topic, new_order, old_order, without_engagement
from three_parts import ordered, scores


def topic(name: str, posts: int, channels: int, sources: int, score: float | None = None, scored: int = 0, total: float | None = None) -> Topic:
    """Build a topic."""

    return Topic(name, posts, channels, sources, score, scored, total)


class RankingTests(unittest.TestCase):
    """The three orders."""

    def test_engagement_can_overturn_the_post_count(self) -> None:
        """The old order follows posts; the new one also weighs engagement and coverage."""

        topics = [topic("a", 300, 40, 3, 0.2, 20, 10), topic("b", 280, 90, 3, 0.8, 20, 99), topic("c", 80, 30, 3, 0.5, 20, 5)]
        self.assertEqual(old_order(topics), ["a", "b", "c"])
        self.assertEqual(new_order(topics), ["b", "a", "c"])
        self.assertEqual(without_engagement(topics), ["a", "b", "c"])

    def test_four_scored_posts_are_too_few(self) -> None:
        """A score backed by four posts changes nothing."""

        topics = [topic("a", 30, 3, 3), topic("b", 20, 2, 2, 1.0, 4), topic("c", 10, 1, 1)]
        self.assertEqual(new_order(topics), ["a", "b", "c"])

    def test_three_parts_follow_the_server(self) -> None:
        """Same cases as apps/server/internal/ranking: a missing number is not a zero, and size can beat freshness."""

        values = scores({"all": (200, 1_000_000, 2000), "press": (200, None, 2000), "silent": (200, 0, 2000), "empty": (0, None, 0)})
        self.assertEqual({topic: round(value, 1) for topic, value in values.items()}, {"all": 100, "press": 100, "silent": 75, "empty": 0})
        self.assertEqual(ordered(scores({"fresh": (80, 400, 85), "large": (70, 1_200_000, 900)})), ["large", "fresh"])

    def test_best_post_leaves_with_its_channel_and_source(self) -> None:
        """Posts, channels, sources and the average are all recounted."""

        row = {"id": "a", "interactions_total": 107.0, "day": [["1", "tiktok", "tiktok:x", 100.0, 1.0], ["2", "news", "news:y", None, None],
                                                               ["3", "threads", None, 7.0, 0.4]]}
        self.assertEqual(without_best_post(row), Topic("a", 2, 1, 2, 0.4, 1, 7.0))
        self.assertIsNone(without_best_post({**row, "day": [["2", "news", "news:y", None, None]]}))


if __name__ == "__main__":
    unittest.main()
