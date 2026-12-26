"""Verify the delay factor after throttled polls and the pause of refused searches."""

import unittest

from facebook_scraper.pacing import MAX_FACTOR, Pace, SearchBreaker


class PaceTests(unittest.TestCase):
    """Doubling on throttles, gradual recovery."""

    def test_doubles_up_to_the_cap_and_recovers_to_normal(self) -> None:
        """Throttled polls double the delays up to the cap; clean polls ease them back to one."""

        pace = Pace()
        pace.throttled()
        self.assertEqual(pace.factor, 2)
        for _ in range(5):
            pace.throttled()
        self.assertEqual(pace.factor, MAX_FACTOR)
        pace.clean()
        self.assertLess(pace.factor, MAX_FACTOR)
        self.assertGreater(pace.factor, 1)
        for _ in range(20):
            pace.clean()
        self.assertEqual(pace.factor, 1)


class SearchBreakerTests(unittest.TestCase):
    """Search pause after a refusal."""

    def test_pauses_longer_after_each_block_and_resets_on_success(self) -> None:
        """One hour, then two, at most six; a successful search clears the history."""

        now = [0.0]
        breaker = SearchBreaker(clock=lambda: now[0])
        self.assertFalse(breaker.is_open)
        for hours in (1, 2, 4, 6, 6):
            breaker.blocked()
            now[0] += hours * 3600 - 1
            self.assertTrue(breaker.is_open)
            now[0] += 1
            self.assertFalse(breaker.is_open)
        breaker.succeeded()
        breaker.blocked()
        now[0] += 3600
        self.assertFalse(breaker.is_open)


if __name__ == "__main__":
    unittest.main()
