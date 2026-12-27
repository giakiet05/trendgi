"""Second clustering pass over leftover posts: which clusters are worth a language model call."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.matching import Proposal
from trend_processor.processing.regroup import is_hot, worth_asking
from trend_processor.storage.processing import EligibleDocument
from trend_processor.worker.schemas import MatchingParameters, TrendParameters

T = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
SOURCES = ("news", "tiktok", "youtube")


def posts(count: int, *, hours: float = 1, channels: int = 10, sources: int = 3, naive: bool = False) -> list[EligibleDocument]:
    """Return posts of one cluster, all published `hours` before T."""

    at = T - timedelta(hours=hours)
    return [EligibleDocument(f"d{index}", f"i{index}", SOURCES[index % sources], at.replace(tzinfo=None) if naive else at, "", f"c{index % channels}")
            for index in range(count)]


class RegroupTests(unittest.TestCase):
    """Rules of `worth_asking`."""

    def test_heat_needs_posts_channels_and_sources(self) -> None:
        """Each opening number of a trend is needed, counted over the last 24 hours only."""

        rules = TrendParameters()
        self.assertTrue(is_hot(posts(40), T, rules))
        self.assertTrue(is_hot(posts(40, naive=True), T, rules))
        self.assertFalse(is_hot(posts(39), T, rules))
        self.assertFalse(is_hot(posts(40, channels=9), T, rules))
        self.assertFalse(is_hot(posts(40, sources=2), T, rules))
        self.assertFalse(is_hot(posts(400, hours=24), T, rules))
        self.assertFalse(is_hot(posts(40, hours=-1), T, rules))

    def test_a_known_topic_is_followed_after_it_cools_down(self) -> None:
        """A cold cluster is asked about only when it holds a good part of a topic."""

        cold = posts(40, hours=60)

        def asked(shared: int, share: float) -> bool:
            """Tell whether a cold cluster near one topic is asked about."""

            return worth_asking(cold, [Proposal("t", shared, 0.1, share, 0.9)], T, MatchingParameters(), TrendParameters())

        self.assertTrue(asked(10, 0.25))
        self.assertFalse(asked(10, 0.24))
        self.assertFalse(asked(0, 0.0))
        self.assertFalse(worth_asking(cold, [], T, MatchingParameters(), TrendParameters()))


if __name__ == "__main__":
    unittest.main()
