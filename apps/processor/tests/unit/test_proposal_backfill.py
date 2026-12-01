"""Unit tests for the keyword proposal namespace backfill (ADR-0038)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from trend_processor.proposal_backfill import RUNS, backfill_proposal_namespace
from trend_processor.storage.processing import KEYWORD_PROPOSALS


class FakeCollection:
    """In-memory collection with the filters the backfill uses: equality, `$exists` and `$in`."""

    def __init__(self, documents: list[dict]) -> None:
        """Keep the documents."""

        self.documents = documents

    @staticmethod
    def _matches(document: dict, query: dict) -> bool:
        """Report whether one document matches a flat query."""

        for key, condition in query.items():
            if isinstance(condition, dict) and "$exists" in condition:
                if (key in document) != condition["$exists"]:
                    return False
            elif isinstance(condition, dict) and "$in" in condition:
                if document.get(key) not in condition["$in"]:
                    return False
            elif document.get(key) != condition:
                return False
        return True

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        """Return copies of the matching documents."""

        return [dict(document) for document in self.documents if self._matches(document, query)]

    def bulk_write(self, writes: list, ordered: bool) -> SimpleNamespace:
        """Apply `UpdateMany` `$set` writes and count modified documents."""

        modified = 0
        for write in writes:
            query, update = write._filter, write._doc
            for document in self.documents:
                if self._matches(document, query):
                    document.update(update["$set"])
                    modified += 1
        return SimpleNamespace(modified_count=modified)


class BackfillTests(unittest.TestCase):
    """Namespaces come from the creating run; only the missing field is added."""

    def setUp(self) -> None:
        """Seed one live run, one backtest run, and proposals of both plus an unknown run."""

        self.proposals = FakeCollection([
            {"_id": "p1", "created_by_run_id": "live-run", "status": "APPROVED", "revision": 1},
            {"_id": "p2", "created_by_run_id": "bt-run", "status": "PENDING", "revision": 0},
            {"_id": "p3", "created_by_run_id": "bt-run", "status": "EXPIRED", "revision": 1},
            {"_id": "p4", "created_by_run_id": "gone-run", "status": "PENDING", "revision": 0},
            {"_id": "p5", "created_by_run_id": "bt-run", "status": "PENDING", "namespace": "kept", "revision": 0},
        ])
        runs = FakeCollection([
            {"_id": "live-run", "parameters": {"topic_namespace": None}},
            {"_id": "bt-run", "parameters": {"topic_namespace": "bt-66k-v08-episode"}},
        ])
        self.db = {KEYWORD_PROPOSALS: self.proposals, RUNS: runs}

    def by_id(self) -> dict[str, dict]:
        """Index the stored proposals by ID."""

        return {document["_id"]: document for document in self.proposals.documents}

    def test_dry_run_counts_without_writing(self) -> None:
        """A dry run reports per namespace and status, and leaves every document as it was."""

        result = backfill_proposal_namespace(self.db, dry_run=True)
        self.assertEqual(result, {"missing": 4, "updated": 0, "unknown_run": 1,
                                  "by_namespace": {"(live) APPROVED": 1, "bt-66k-v08-episode EXPIRED": 1, "bt-66k-v08-episode PENDING": 1}})
        self.assertTrue(all("namespace" not in document for key, document in self.by_id().items() if key != "p5"))

    def test_adds_the_run_namespace_only(self) -> None:
        """Live proposals get null, backtest ones the series; unknown runs and existing values stay untouched."""

        result = backfill_proposal_namespace(self.db)
        self.assertEqual((result["missing"], result["updated"], result["unknown_run"]), (4, 3, 1))
        stored = self.by_id()
        self.assertIsNone(stored["p1"]["namespace"])
        self.assertEqual((stored["p2"]["namespace"], stored["p3"]["namespace"]), ("bt-66k-v08-episode", "bt-66k-v08-episode"))
        self.assertNotIn("namespace", stored["p4"])
        self.assertEqual(stored["p5"]["namespace"], "kept")
        self.assertEqual((stored["p2"]["status"], stored["p3"]["status"], stored["p3"]["revision"]), ("PENDING", "EXPIRED", 1))
        self.assertEqual(backfill_proposal_namespace(self.db)["updated"], 0)


if __name__ == "__main__":
    unittest.main()
