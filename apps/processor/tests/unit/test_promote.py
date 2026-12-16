"""Unit tests for Promote Backtest -> Live and Rollback via namespace swap (plan v0.9.18)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from trend_processor.promote import (
    PROMOTIONS_COLLECTION,
    RUNS,
    SWAPPED_COLLECTIONS,
    promote_namespace,
    rollback_namespace,
)
from trend_processor.storage.processing import KEYWORD_PROPOSALS, TOPICS, TRENDS

T0 = datetime(2026, 12, 15, 4, 0, 0, tzinfo=timezone.utc)


def _nested_get(doc: dict, path: str) -> tuple[bool, object]:
    """Read a dotted field path and report whether the key existed."""

    cur: object = doc
    parts = path.split(".")
    for part in parts[:-1]:
        if not isinstance(cur, dict) or part not in cur:
            return False, None
        cur = cur[part]
    if not isinstance(cur, dict) or parts[-1] not in cur:
        return False, None
    return True, cur[parts[-1]]


def _nested_set(doc: dict, path: str, value: object) -> None:
    """Write a dotted field path, creating intermediate dicts as needed."""

    cur = doc
    parts = path.split(".")
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            cur[part] = {}
        cur = cur[part]
    cur[parts[-1]] = value


def _matches(doc: dict, query: dict) -> bool:
    """Evaluate the small MongoDB filter subset used by `promote.py`."""

    for key, cond in query.items():
        if key == "$or":
            if not any(_matches(doc, branch) for branch in cond):
                return False
            continue
        exists, val = _nested_get(doc, key)
        if isinstance(cond, dict):
            if "$exists" in cond and exists != cond["$exists"]:
                return False
            if "$in" in cond and val not in cond["$in"]:
                return False
        else:
            if not exists and cond is not None:
                return False
            if val != cond:
                return False
    return True


class _MemCollection:
    """Minimal in-memory Mongo collection for namespace swap tests."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows: list[dict] = [dict(r) for r in (rows or [])]

    def count_documents(self, query: dict) -> int:
        return sum(1 for row in self.rows if _matches(row, query))

    def update_many(self, query: dict, update: dict) -> None:
        for row in self.rows:
            if _matches(row, query):
                for path, val in (update.get("$set") or {}).items():
                    _nested_set(row, path, val)

    def insert_one(self, doc: dict) -> None:
        self.rows.append(dict(doc))

    def find_one(self, query: dict | None = None, sort: list[tuple[str, int]] | None = None) -> dict | None:
        matched = [row for row in self.rows if _matches(row, query or {})]
        if not matched:
            return None
        if sort:
            field, direction = sort[0]
            matched.sort(key=lambda r: r.get(field), reverse=direction < 0)
        return matched[0]


class PromoteNamespaceTests(unittest.TestCase):
    """Verify dry-run, atomic swap, active-run guard, proposal isolation, and rollback."""

    def _db(self, *, active_live_run: bool = False) -> dict[str, _MemCollection]:
        db: dict[str, _MemCollection] = {col: _MemCollection() for col in (*SWAPPED_COLLECTIONS, RUNS, KEYWORD_PROPOSALS, PROMOTIONS_COLLECTION)}
        db[TOPICS].rows = [
            {"_id": "live-t1", "namespace": None},
            {"_id": "live-t2"},  # legacy doc without explicit namespace key
            {"_id": "bt-t1", "namespace": "bt-v0918"},
        ]
        db[TRENDS].rows = [
            {"_id": "live-tr1", "namespace": None},
            {"_id": "bt-tr1", "namespace": "bt-v0918"},
            {"_id": "bt-tr2", "namespace": "bt-v0918"},
        ]
        db[RUNS].rows = [
            {"_id": "run-live-1", "status": "RUNNING" if active_live_run else "COMPLETED", "parameters": {"topic_namespace": None}},
            {"_id": "run-bt-1", "status": "COMPLETED", "parameters": {"topic_namespace": "bt-v0918"}},
        ]
        db[KEYWORD_PROPOSALS].rows = [
            {"_id": "kp-live", "namespace": None},
            {"_id": "kp-bt", "namespace": "bt-v0918"},
        ]
        return db

    def test_dry_run_reports_counts_without_mutating(self) -> None:
        """Dry run validates and returns counts while leaving every collection untouched."""

        db = self._db()
        res = promote_namespace(db, "bt-v0918", archive_namespace="archive-test", dry_run=True, now=T0)
        self.assertTrue(res["dry_run"])
        self.assertEqual(res["live_archived_counts"][TOPICS], 2)
        self.assertEqual(res["incoming_promoted_counts"][TRENDS], 2)
        self.assertEqual(db[TOPICS].count_documents({"namespace": "bt-v0918"}), 1)
        self.assertEqual(len(db[PROMOTIONS_COLLECTION].rows), 0)

    def test_blocks_when_live_run_is_active(self) -> None:
        """Promotion refuses to run while a live pipeline run is RUNNING or QUEUED."""

        db = self._db(active_live_run=True)
        with self.assertRaises(RuntimeError):
            promote_namespace(db, "bt-v0918", now=T0)

    def test_promote_and_rollback_preserve_data_and_skip_proposals(self) -> None:
        """Promote swaps live <-> archive and backtest -> live, leaves keyword_proposals intact, and rolls back cleanly."""

        db = self._db()
        promoted = promote_namespace(db, "bt-v0918", archive_namespace="archive-20261215", now=T0)
        self.assertEqual(promoted["archive_namespace"], "archive-20261215")
        # Backtest docs are now live; previous live docs are archived.
        self.assertEqual(db[TOPICS].count_documents({"namespace": None}), 1)
        self.assertEqual(db[TOPICS].count_documents({"namespace": "archive-20261215"}), 2)
        self.assertEqual(db[TRENDS].count_documents({"namespace": None}), 2)
        self.assertEqual(db[RUNS].count_documents({"parameters.topic_namespace": None}), 1)
        # Backtest keyword_proposals stay isolated and are never promoted to live.
        self.assertEqual(db[KEYWORD_PROPOSALS].count_documents({"namespace": "bt-v0918"}), 1)
        self.assertEqual(db[KEYWORD_PROPOSALS].count_documents({"namespace": None}), 1)
        self.assertEqual(len(db[PROMOTIONS_COLLECTION].rows), 1)

        # Rollback restores the original 2 live topics and 1 live trend.
        rollback_namespace(db, "archive-20261215", displaced_namespace="rollback-20261215", now=T0)
        self.assertEqual(db[TOPICS].count_documents({"namespace": None}), 2)
        self.assertEqual(db[TRENDS].count_documents({"namespace": None}), 1)
        self.assertEqual(db[TOPICS].count_documents({"namespace": "rollback-20261215"}), 1)
        self.assertEqual(len(db[PROMOTIONS_COLLECTION].rows), 2)


if __name__ == "__main__":
    unittest.main()
