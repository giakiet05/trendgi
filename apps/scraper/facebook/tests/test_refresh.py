"""Verify which posts are reopened for their counters, how many, and that the choice survives a restart."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from facebook_scraper.refresh import MAX_AGE, RefreshLedger, refreshable

NOW = datetime(2026, 12, 26, 12, tzinfo=timezone.utc)


def event(post_id: str, *, age: float, seen_age: float, likes: int | None = 100, seed: str | None = "k14vn",
          url: str | None = None) -> dict:
    """Build the event fields the ledger reads.

    @param post_id: Post ID.
    @param age: Hours since publication at ``NOW``.
    @param seen_age: Age of the post in hours when it was collected.
    @param likes: Observed likes; None leaves the counter unobserved.
    @param seed: Seed of the post; None marks a keyword result.
    @param url: Post URL; defaults to a permalink.
    @returns: A partial raw event.
    """

    published = NOW - timedelta(hours=age)
    return {"external_id": post_id, "url": url or f"https://www.facebook.com/k14vn/posts/{post_id}/",
            "published_at": published.isoformat(), "collected_at": (published + timedelta(hours=seen_age)).isoformat(),
            "metrics": {"likes": likes, "comments": 0, "shares": 0}, "discovery": {"target": seed, "query": None}}


class RefreshLedgerTests(unittest.TestCase):
    """Selection, budgets and persistence."""

    def setUp(self) -> None:
        """Give each test its own data directory."""

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def ledger(self, per_day: int = 50, per_poll: int = 5) -> RefreshLedger:
        """Open the ledger of the test's directory."""

        return RefreshLedger.in_directory(self.directory, per_day, per_poll)

    def ids(self, ledger: RefreshLedger, now: datetime = NOW, exclude: tuple[str, ...] = ()) -> list[str]:
        """Return the due post IDs in order."""

        return [post.external_id for post in ledger.due(now, exclude)]

    def test_picks_the_fastest_growing_posts_last_seen_young(self) -> None:
        """Only day-old posts with enough interactions, last read young, are due; velocity orders them."""

        ledger = self.ledger()
        ledger.record([
            event("1", age=25, seen_age=5, likes=100), event("2", age=25, seen_age=1, likes=60),
            event("3", age=25, seen_age=20, likes=9000), event("4", age=10, seen_age=5, likes=9000),
            event("5", age=25, seen_age=5, likes=3), event("6", age=60, seen_age=5, likes=9000),
        ], NOW)
        self.assertEqual(self.ids(ledger), ["2", "1"])
        self.assertEqual(self.ids(ledger, exclude=("2",)), ["1"])

    def test_a_later_observation_replaces_the_earlier_one(self) -> None:
        """A post the feed showed again late no longer needs a refresh."""

        ledger = self.ledger()
        ledger.record([event("1", age=25, seen_age=2)], NOW)
        ledger.record([event("1", age=25, seen_age=24)], NOW)
        self.assertEqual(self.ids(ledger), [])

    def test_budgets_limit_a_poll_and_a_day_and_survive_a_restart(self) -> None:
        """Each post is opened once, five per poll at most, and the daily budget is remembered on disk."""

        ledger = self.ledger(per_day=3, per_poll=2)
        ledger.record([event(str(index), age=25, seen_age=2, likes=100 + index) for index in range(1, 7)], NOW)
        first = ledger.due(NOW)
        self.assertEqual([post.external_id for post in first], ["6", "5"])
        for post in first:
            ledger.opened(post, NOW)
        ledger.record([], NOW)
        restarted = self.ledger(per_day=3, per_poll=2)
        self.assertEqual(self.ids(restarted), ["4"])
        restarted.opened(restarted.due(NOW)[0], NOW)
        self.assertEqual(self.ids(restarted), [])
        # The next day the budget is free again and the remaining posts are still inside their age range.
        later = NOW + timedelta(hours=22)
        self.assertEqual(self.ids(restarted, later), [])
        restarted.record([event("9", age=0, seen_age=2)], later)
        self.assertEqual(self.ids(restarted, NOW + timedelta(hours=25)), ["9"])

    def test_expired_posts_leave_the_file(self) -> None:
        """The file holds only posts that can still be reopened, without text or author."""

        ledger = self.ledger()
        ledger.record([event("1", age=25, seen_age=2)], NOW)
        ledger.record([event("2", age=0, seen_age=0)], NOW + MAX_AGE)
        stored = json.loads((self.directory / "refresh-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual([row["external_id"] for row in stored["posts"]], ["2"])
        self.assertEqual(set(stored["posts"][0]), {"external_id", "url", "seed", "published_at", "seen_at", "engagement"})

    def test_unusable_events_are_not_candidates(self) -> None:
        """Keyword results, missing counters, missing times, reels and videos are left out."""

        self.assertIsNotNone(refreshable(event("1", age=1, seen_age=1)))
        self.assertIsNone(refreshable(event("1", age=1, seen_age=1, seed=None)))
        self.assertIsNone(refreshable(event("1", age=1, seen_age=1, likes=None)))
        self.assertIsNone(refreshable(event("1", age=1, seen_age=1, url="https://www.facebook.com/reel/1/")))
        self.assertIsNone(refreshable(event("1", age=1, seen_age=1, url="https://www.facebook.com/k14vn/videos/1/")))
        self.assertIsNone(refreshable({**event("1", age=1, seen_age=1), "published_at": None}))
        self.assertIsNone(refreshable({**event("1", age=1, seen_age=1), "metrics": None}))

    def test_disabled_or_broken_storage_never_fails_a_poll(self) -> None:
        """A zero budget or a missing directory disables refreshes; a corrupt file starts empty."""

        for ledger in (self.ledger(per_day=0), RefreshLedger(None, 50, 5)):
            ledger.record([event("1", age=25, seen_age=2)], NOW)
            self.assertFalse(ledger.enabled)
            self.assertEqual(self.ids(ledger), [])
        with self.assertLogs("scraper.facebook", "WARNING"):
            self.assertFalse(RefreshLedger.in_directory(self.directory / "missing", 50, 5).enabled)
        for broken in ("{", "[]", '{"posts": [{"external_id": "1"}]}'):
            (self.directory / "refresh-ledger.json").write_text(broken, encoding="utf-8")
            with self.subTest(broken=broken), self.assertLogs("scraper.facebook", "WARNING"):
                self.assertEqual(self.ids(self.ledger()), [])


if __name__ == "__main__":
    unittest.main()
