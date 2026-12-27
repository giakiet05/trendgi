"""What STORE_OBSERVATIONS drops, and which clusters count as foreign."""

from __future__ import annotations

import unittest
from datetime import timedelta

from fixtures import observation, raw_event
from trend_processor.preprocessing.intake import (
    BOT,
    MISSING_TIME,
    REPLY,
    TOO_OLD,
    skip_reason,
)
from trend_processor.processing.language import is_foreign, vietnamese_share

WEEK = timedelta(days=7)


class SkipReasonTests(unittest.TestCase):
    """One reason per dropped record."""

    def reason(self, **overrides: object) -> str | None:
        """Judge one raw event crawled on 10 November at noon."""

        return skip_reason(observation(raw_event(**{"collected_at": "2026-11-10T12:00:00Z", **overrides})), WEEK)

    def test_age_is_measured_at_crawl_time(self) -> None:
        """Exactly seven days is stored, a second more is not."""

        self.assertIsNone(self.reason(published_at="2026-11-03T12:00:00Z"))
        self.assertEqual(self.reason(published_at="2026-11-03T11:59:59Z"), TOO_OLD)

    def test_missing_time_is_never_replaced_by_the_crawl_time(self) -> None:
        """A post without a publish time is dropped and counted apart."""

        self.assertEqual(self.reason(published_at=None), MISSING_TIME)

    def test_bots_and_replies(self) -> None:
        """Bot authors and Threads replies are dropped."""

        author = {"external_id": None, "username": "meta.ai", "display_name": None, "followers": None, "verified": None}
        fresh = {"source": "threads", "published_at": "2026-11-10T11:00:00Z"}
        self.assertEqual(self.reason(**fresh, author=author), BOT)
        content = {**raw_event()["content"], "text": "@zi_kakaka\nai đúng ai sai tự biết"}
        self.assertEqual(self.reason(**fresh, author={**author, "username": "user"}, content=content), REPLY)
        self.assertIsNone(self.reason(published_at="2026-11-10T11:00:00Z", content=content))


class LanguageTests(unittest.TestCase):
    """A cluster is foreign under 30% Vietnamese posts."""

    def test_threshold(self) -> None:
        """Three of ten is Vietnamese, two of ten is foreign."""

        def cluster(vietnamese: int) -> list[str]:
            return ["Giá vàng tăng mạnh"] * vietnamese + ["breaking news today"] * (10 - vietnamese)

        self.assertFalse(is_foreign(cluster(3), 0.30))
        self.assertTrue(is_foreign(cluster(2), 0.30))

    def test_little_evidence_is_never_foreign(self) -> None:
        """Four texts are too few; blank texts do not count."""

        self.assertFalse(is_foreign(["hello"] * 4 + ["", " "], 0.30))
        self.assertTrue(is_foreign(["hello"] * 5, 0.30))
        self.assertEqual(vietnamese_share([]), 1.0)

    def test_french_accents_are_not_vietnamese(self) -> None:
        """Accents other languages use do not make a text Vietnamese."""

        self.assertEqual(vietnamese_share(["café à la crème"]), 0.0)


if __name__ == "__main__":
    unittest.main()
