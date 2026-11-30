"""Unit tests for ending open trends of ARCHIVED topics (plan v0.8 section 3.9, ADR-0033)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.topic_status import ARCHIVED_AFTER, DORMANT_AFTER
from trend_processor.steps.evaluate_trends import topic_archived

T = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)


class TopicArchivedTests(unittest.TestCase):
    """`topic_archived` follows the same thresholds as the stored lifecycle status."""

    def test_active_and_dormant_topics_keep_their_trends(self) -> None:
        self.assertFalse(topic_archived({"last_seen_at": T}, T))
        self.assertFalse(topic_archived({"last_seen_at": T - DORMANT_AFTER - timedelta(hours=1)}, T))

    def test_archived_topic_ends_its_trend(self) -> None:
        self.assertTrue(topic_archived({"last_seen_at": T - ARCHIVED_AFTER - timedelta(minutes=1)}, T))

    def test_naive_times_and_unknown_topics(self) -> None:
        self.assertTrue(topic_archived({"last_seen_at": (T - ARCHIVED_AFTER - timedelta(hours=1)).replace(tzinfo=None)}, T))
        self.assertFalse(topic_archived(None, T))
        self.assertFalse(topic_archived({}, T))


if __name__ == "__main__":
    unittest.main()
