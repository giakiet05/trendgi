"""Verify per-target outcomes and how the worker exposes them."""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from scraper_shared.api.worker import _result_payload
from scraper_shared.targets import TargetOutcomes


def item(identity: str, hours_ago: float | None) -> dict:
    """Build the two event fields outcomes read."""

    published = None if hours_ago is None else (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z")
    return {"external_id": identity, "published_at": published}


class TargetOutcomeTests(unittest.TestCase):
    """Cover counting, final states and the HTTP payload."""

    def test_counts_distinct_recent_items(self) -> None:
        """Count an item once, and as recent only when it was published within a day."""

        outcomes = TargetOutcomes(["a", "keyword:giá vàng"], {"keyword:giá vàng"}, seed_limit=50)
        newest = item("1", 2)
        outcomes.complete("a", [newest, newest, item("2", 30), item("3", None)])
        row, keyword = outcomes.snapshot()
        self.assertEqual((row["item_count"], row["posts_per_day"], row["latest_published_at"]), (3, 1, newest["published_at"]))
        self.assertEqual((keyword["kind"], keyword["key"], keyword["state"]), ("KEYWORD", "giá vàng", "NOT_ATTEMPTED"))

    def test_posts_per_day_extrapolates_a_day_cut_short(self) -> None:
        """Nine posts in three hours before a cut are a busy seed; a crawl that saw its whole window is counted."""

        outcomes = TargetOutcomes(["cut", "old", "few", "burst"], set(), seed_limit=5)
        cut = [item(str(n), 3 * n / 8) for n in range(9)]
        outcomes.complete("cut", cut)
        outcomes.complete("old", [*cut, item("old", 30)])
        outcomes.fail("few", "TARGET_TIMEOUT", cut[:4])
        outcomes.complete("burst", [item(str(n), 0.1) for n in range(5)])
        whole = TargetOutcomes(["whole"], set(), seed_limit=50)
        whole.complete("whole", cut)
        walled = TargetOutcomes(["walled"], set(), seed_limit=50, always_cut=True)
        walled.complete("walled", cut[:4])
        rates = {row["key"]: row["posts_per_day"] for part in (outcomes, whole, walled) for row in part.snapshot()}
        self.assertAlmostEqual(rates.pop("cut"), 72, delta=0.5)
        self.assertEqual(rates, {"old": 9, "few": 4, "burst": 120, "whole": 9, "walled": 4})

    def test_last_report_wins_and_unknown_names_are_ignored(self) -> None:
        """A successful retry replaces a failure; local feeds never appear."""

        outcomes = TargetOutcomes(["a"], set(), seed_limit=50)
        outcomes.fail("a", "RATE_LIMITED")
        self.assertEqual(outcomes.failed, 1)
        outcomes.complete("a", [])
        outcomes.complete("feed:for_you", [item("9", 1)])
        self.assertEqual((outcomes.failed, len(outcomes.snapshot())), (0, 1))
        self.assertIsNone(outcomes.snapshot()[0]["error_code"])

    def test_payload_separates_untried_targets(self) -> None:
        """Expose NOT_ATTEMPTED separately, and defaults for sources without outcomes."""

        outcomes = TargetOutcomes(["a", "b", "c"], set(), seed_limit=50)
        outcomes.fail("a", "HTTP_404")
        payload = _result_payload(SimpleNamespace(status="DEGRADED", targets_requested=3, targets_failed=1, items_published=0,
                                                  targets=outcomes.snapshot(), rate_limit_pauses=2))
        self.assertEqual((payload.targets_failed, payload.targets_not_attempted, payload.rate_limit_pauses), (1, 2, 2))
        self.assertEqual(payload.targets[0].error_code, "HTTP_404")
        plain = _result_payload(SimpleNamespace(status="HEALTHY", targets_requested=3, targets_failed=0, items_published=0))
        self.assertEqual((plain.targets, plain.targets_not_attempted), ([], 0))
