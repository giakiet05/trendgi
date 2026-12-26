"""Unit tests for the engagement score used to rank topics."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.engagement import (
    MIN_GROUP_POSTS,
    EngagedPost,
    age_group,
    place,
    post_scores,
    topic_engagement,
)

T = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)


def posts(source: str, values: list[float], *, age_hours: float = 1, prefix: str = "") -> list[EngagedPost]:
    """Build posts of one source and age, one per interaction count; IDs are `{source}{prefix}-{index}`."""

    return [EngagedPost(f"{source}{prefix}-{index}", source, T - timedelta(hours=age_hours), T, value) for index, value in enumerate(values)]


class PlaceTests(unittest.TestCase):
    """Place of a value among others."""

    def test_runs_from_zero_to_one_and_ties_meet_in_the_middle(self) -> None:
        """The lowest value is 0, the highest 1, and equal values share one place."""

        self.assertEqual([place(value, [1, 2, 3, 4, 5]) for value in (1, 3, 5)], [0, 0.5, 1])
        self.assertEqual(place(0, [0, 0, 0, 9, 9]), 0.25)
        self.assertEqual(place(9, [0, 0, 0, 9, 9]), 0.875)
        self.assertEqual(place(7, [7, 7, 7]), 0.5)
        self.assertEqual(place(7, [7]), 0.5)


class PostScoreTests(unittest.TestCase):
    """Posts are compared inside their source and age group."""

    def test_age_is_taken_when_the_numbers_were_read(self) -> None:
        """A post read an hour after publishing is young, however long ago that was."""

        published = T - timedelta(days=6)
        self.assertEqual([age_group(published, published + timedelta(hours=hours)) for hours in (0, 5.9, 6, 23.9, 24, 71.9, 72, 140)],
                         [0, 0, 1, 1, 2, 2, 3, 3])

    def test_sources_are_not_compared_with_each_other(self) -> None:
        """The best Threads post scores as high as the best TikTok post with a thousand times the interactions."""

        scores = post_scores([*posts("tiktok", [value * 1000.0 for value in range(40)]), *posts("threads", [float(value) for value in range(40)])])
        self.assertEqual(scores["tiktok-39"], 1)
        self.assertEqual(scores["threads-39"], 1)
        self.assertEqual(scores["threads-20"], scores["tiktok-20"])

    def test_large_groups_compare_within_an_age(self) -> None:
        """A young post is not compared with old ones that had days to collect interactions."""

        young = posts("facebook", [float(value) for value in range(MIN_GROUP_POSTS)], age_hours=1, prefix="-young")
        old = posts("facebook", [1000.0 + value for value in range(MIN_GROUP_POSTS)], age_hours=100, prefix="-old")
        scores = post_scores([*young, *old])
        self.assertEqual(scores[f"facebook-young-{MIN_GROUP_POSTS - 1}"], 1)
        self.assertEqual(scores["facebook-old-0"], 0)

    def test_small_groups_fall_back_to_the_whole_source(self) -> None:
        """A group one post short of the minimum is compared with every post of its source."""

        young = posts("facebook", [float(value) for value in range(MIN_GROUP_POSTS - 1)], age_hours=1, prefix="-young")
        old = posts("facebook", [1000.0 + value for value in range(MIN_GROUP_POSTS)], age_hours=100, prefix="-old")
        scores = post_scores([*young, *old])
        self.assertAlmostEqual(scores[f"facebook-young-{MIN_GROUP_POSTS - 2}"], (MIN_GROUP_POSTS - 2) / (2 * MIN_GROUP_POSTS - 2))
        self.assertEqual(scores["facebook-old-0"], 0)


class TopicEngagementTests(unittest.TestCase):
    """Average over the scored posts of a topic."""

    def test_posts_without_a_score_are_left_out_not_zero(self) -> None:
        """News posts change neither the average nor the count."""

        found = topic_engagement(["a", "news-1", "b", "news-2"], {"a": 0.9, "b": 0.5, "other": 0.1})
        self.assertEqual((found.score, found.posts), (0.7, 2))

    def test_news_only_topic_has_no_score(self) -> None:
        """A topic of News posts gets None, never 0."""

        found = topic_engagement(["news-1", "news-2"], {"a": 0.9})
        self.assertEqual((found.score, found.posts), (None, 0))


if __name__ == "__main__":
    unittest.main()
