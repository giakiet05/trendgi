"""Unit tests for ratio-based News poll health classification (plan v0.9.18)."""

from __future__ import annotations

import unittest

from news_scraper.service import classify_poll_health
from trend_contracts import HealthStatus


class NewsHealthClassificationTests(unittest.TestCase):
    """Verify isolated RSS feed failures on large polls stay HEALTHY while real outages degrade."""

    def test_large_poll_with_isolated_feed_failure_is_healthy(self) -> None:
        status = classify_poll_health(feeds_collected=198, feeds_discovered=200, publishers_failed=0, feed_failures=2)
        self.assertEqual(status, HealthStatus.HEALTHY)

    def test_large_poll_above_ten_percent_failures_is_degraded(self) -> None:
        status = classify_poll_health(feeds_collected=175, feeds_discovered=200, publishers_failed=0, feed_failures=25)
        self.assertEqual(status, HealthStatus.DEGRADED)

    def test_small_poll_with_any_feed_failure_is_degraded(self) -> None:
        status = classify_poll_health(feeds_collected=1, feeds_discovered=2, publishers_failed=0, feed_failures=1)
        self.assertEqual(status, HealthStatus.DEGRADED)

    def test_publisher_failure_always_degrades(self) -> None:
        status = classify_poll_health(feeds_collected=190, feeds_discovered=200, publishers_failed=1, feed_failures=0)
        self.assertEqual(status, HealthStatus.DEGRADED)

    def test_zero_feeds_collected_is_down(self) -> None:
        status = classify_poll_health(feeds_collected=0, feeds_discovered=50, publishers_failed=5, feed_failures=50)
        self.assertEqual(status, HealthStatus.DOWN)


if __name__ == "__main__":
    unittest.main()
