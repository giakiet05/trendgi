"""Check publication cutoffs and query-relevance matching used by the scrapers."""

import unittest
from datetime import datetime, timezone

from scraper_shared.recency import (
    fold,
    is_older,
    mentions_query,
    published_cutoff,
    query_terms,
)

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=timezone.utc)


class RecencyTests(unittest.TestCase):
    """Cover the cutoff arithmetic and timestamp parsing edge cases."""

    def test_cutoff_is_disabled_by_zero_and_rejects_negative_ages(self) -> None:
        """Treat 0 as no cutoff and negative ages as configuration errors."""

        self.assertIsNone(published_cutoff(0, NOW))
        self.assertEqual(published_cutoff(168, NOW), datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc))
        with self.assertRaises(ValueError):
            published_cutoff(-1, NOW)

    def test_is_older_handles_offsets_and_keeps_unknown_dates(self) -> None:
        """Compare aware times across offsets; keep posts whose date is missing or unparseable."""

        cutoff = published_cutoff(168, NOW)
        self.assertTrue(is_older("2026-11-09T11:59:59Z", cutoff))
        self.assertFalse(is_older("2026-11-09T19:00:00+07:00", cutoff))
        self.assertFalse(is_older("2026-11-15T00:00:00", cutoff))
        for value in (None, "", "yesterday"):
            self.assertFalse(is_older(value, cutoff))
        self.assertFalse(is_older("2020-01-01T00:00:00Z", None))


class RelevanceTests(unittest.TestCase):
    """Cover Vietnamese folding and the subject-word heuristic."""

    def test_fold_removes_case_accents_and_extra_spaces(self) -> None:
        """Map Vietnamese letters, including đ, to plain lowercase ASCII."""

        self.assertEqual(fold("  Đêm   Diễn BIGBANG "), "dem dien bigbang")

    def test_query_terms_keep_long_words_or_fall_back_to_the_phrase(self) -> None:
        """Drop short common words; a query made only of short words is matched as a phrase."""

        self.assertEqual(query_terms("đêm diễn BigBang olympia bigbang"), ("bigbang", "olympia"))
        self.assertEqual(query_terms("Hà Nội"), ("ha noi",))
        self.assertEqual(query_terms("   "), ())

    def test_mentions_query_matches_folded_text(self) -> None:
        """Match accent-insensitively and treat an empty term list as relevant."""

        self.assertTrue(mentions_query("Fan BIGBANG xếp hàng", ("bigbang",)))
        self.assertTrue(mentions_query("Ngập ở HÀ NỘI", ("ha noi",)))
        self.assertFalse(mentions_query("trời mưa", ("bigbang",)))
        self.assertTrue(mentions_query("anything", ()))


if __name__ == "__main__":
    unittest.main()
