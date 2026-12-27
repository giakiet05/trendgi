"""Check the counting rules of report.py on small hand-made ranges. Run: python -m unittest test_report"""

import unittest

from report import parse_post, seconds, summarize


class SummaryTests(unittest.TestCase):
    """Cover retries, range limits and new posts."""

    def test_counts_one_range(self) -> None:
        """Count a retried target once, ignore events outside the range and clip the run to it."""

        records = [
            {"run": "a", "at": 50, "event": "challenge_detected"},
            {"run": "a", "at": 100, "event": "challenge_detected"},
            {"run": "a", "at": 110, "event": "target_failed", "target": "x", "code": "RATE_LIMITED"},
            {"run": "a", "at": 111, "event": "crawl_paused", "code": "RATE_LIMITED"},
            {"run": "a", "at": 119, "event": "rate_limit_absorbed", "target": "x", "code": "ENOUGH_ITEMS"},
            {"run": "a", "at": 120, "event": "target_completed", "target": "x"},
            {"run": "a", "at": 130, "event": "target_failed", "target": "y", "code": "TARGET_UNAVAILABLE"},
            {"run": "a", "at": 3700, "event": "target_completed", "target": "z"},
            {"run": "a", "start": 0, "end": None},
        ]
        posts = [{"at": 10, "id": "1", "full": True}, {"at": 105, "id": "1", "full": True},
                 {"at": 106, "id": "2", "full": False}, {"at": 107, "id": "2", "full": True}]
        summary = summarize(records, posts, 100, 3700)
        self.assertEqual((summary.targets, summary.failed, summary.challenges), (2, 1, 1))
        self.assertEqual((summary.posts, summary.new_posts, summary.with_engagement), (3, 1, 2))
        self.assertEqual(summary.crawl_hours, 1)
        self.assertEqual(dict(summary.failures), {"RATE_LIMITED": 1, "TARGET_UNAVAILABLE": 1})
        self.assertEqual(summary.row()["Challenges per 100 targets"], "50.0")
        self.assertEqual(summary.row()["Rate-limit pauses"], "1")
        self.assertEqual(summary.row()["Targets completed despite a 429"], "ENOUGH_ITEMS 1")

    def test_empty_range_has_no_rates(self) -> None:
        """Show no rate instead of dividing by zero."""

        self.assertEqual(summarize([], [], 0, 3600).row()["Challenges per 100 targets"], "-")

    def test_parse_post(self) -> None:
        """Treat a missing count as incomplete and skip lines that are not messages."""

        line = 'CreateTime:2000\t{"external_id":"7","metrics":{"views":1,"likes":0,"comments":0,"shares":null}}'
        self.assertEqual(parse_post(line), {"at": 2.0, "id": "7", "full": False})
        self.assertIsNone(parse_post("Processed a total of 1 messages"))

    def test_seconds_needs_a_time_zone(self) -> None:
        """Reject a local time, which would silently shift the range."""

        self.assertEqual(seconds("1970-01-01T07:00:00+07:00"), 0)
        with self.assertRaises(ValueError):
            seconds("2026-12-26T09:00:00")


if __name__ == "__main__":
    unittest.main()
