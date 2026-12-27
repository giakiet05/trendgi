"""Human decisions read by the pipeline (v0.4 round 3)."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from trend_processor.processing.manual import dismissed_by_user, may_open

T = datetime(2026, 11, 23, tzinfo=timezone.utc)


class MayOpenTests(unittest.TestCase):
    """Hidden topics and dismissal blocks."""

    def test_hidden_topics_never_open(self) -> None:
        """A topic without decisions may open a trend; a hidden one may not, whatever the block says."""

        self.assertTrue(may_open({}, T))
        self.assertTrue(may_open({"hidden": None, "trend_blocked_until": None}, T))
        self.assertFalse(may_open({"hidden": {"reason": "SPAM"}}, T))

    def test_dismissal_block_expires(self) -> None:
        """A block holds until exactly trend_blocked_until; naive stored times are UTC."""

        self.assertFalse(may_open({"trend_blocked_until": T + timedelta(seconds=1)}, T))
        self.assertTrue(may_open({"trend_blocked_until": T}, T))
        self.assertTrue(may_open({"trend_blocked_until": (T - timedelta(seconds=1)).replace(tzinfo=None)}, T))

    def test_dismissed_by_user(self) -> None:
        """Only trends a user dismissed are protected from runs."""

        self.assertTrue(dismissed_by_user({"dismissed_by": "USER"}))
        self.assertFalse(dismissed_by_user({"status": "DISMISSED"}))
        self.assertFalse(dismissed_by_user(None))


class ReanalysisTests(unittest.TestCase):
    """The reanalysis flag forces analysis and is cleared only if unchanged."""

    def test_flag_and_clear(self) -> None:
        """A newer request made during the run survives the clear."""

        from unittest.mock import MagicMock

        from trend_processor.processing.manual import (
            clear_reanalysis,
            reanalysis_requested,
        )

        self.assertFalse(reanalysis_requested(None))
        self.assertFalse(reanalysis_requested({"_id": "t"}))
        document = {"_id": "t", "reanalyze_requested_at": "2026-11-23T10:00:00Z"}
        self.assertTrue(reanalysis_requested(document))
        collection = MagicMock()
        clear_reanalysis(collection, document)
        collection.update_one.assert_called_once_with({"_id": "t", "reanalyze_requested_at": "2026-11-23T10:00:00Z"},
                                                      {"$unset": {"reanalyze_requested_at": ""}})
        collection.reset_mock()
        clear_reanalysis(collection, {"_id": "t"})
        collection.update_one.assert_not_called()


if __name__ == "__main__":
    unittest.main()
