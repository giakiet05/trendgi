"""Unit tests for `item_comments` storage."""

from __future__ import annotations

import unittest

from trend_processor.storage.comments import comments_for_items, upsert_comments


class _MemoryCommentsCollection:
    """In-memory stub for `item_comments` supporting `find` and `bulk_write`."""

    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    def find(self, query: dict, projection: dict | None = None) -> list[dict]:
        ids = set(query.get("_id", {}).get("$in", []))
        status = query.get("status")
        return [
            {"_id": doc_id, **doc}
            for doc_id, doc in self.docs.items()
            if doc_id in ids and (status is None or doc.get("status") == status)
        ]

    def bulk_write(self, ops: list, ordered: bool = False) -> None:
        for op in ops:
            doc_id = op._filter["_id"]
            self.docs[doc_id] = dict(op._doc["$set"])


class ItemCommentsStorageTests(unittest.TestCase):
    """Verify idempotent comment upserts, freshness protection, and like-ordered reads."""

    def test_upsert_keeps_success_over_later_failure_and_orders_by_likes(self) -> None:
        """A later FAILED sample must not overwrite a stored SUCCESS sample, and reads sort by likes descending."""

        col = _MemoryCommentsCollection()
        obs_ok = {
            "content_item_id": "item-1",
            "source": "youtube",
            "collected_at": "2026-12-06T09:00:00Z",
            "content": {
                "comments": {
                    "status": "SUCCESS",
                    "observed_at": "2026-12-06T09:00:00Z",
                    "order": "relevance",
                    "items": [
                        {"external_id": "c1", "text": "Low likes", "likes": 2, "published_at": "2026-12-06T08:00:00Z", "author_hash": "a" * 32, "is_reply": False},
                        {"external_id": "c2", "text": "High likes", "likes": 50, "published_at": "2026-12-06T08:10:00Z", "author_hash": "b" * 32, "is_reply": False},
                    ],
                    "error_code": None,
                }
            },
        }
        self.assertEqual(upsert_comments(col, [obs_ok]), 1)
        obs_fail = {
            "content_item_id": "item-1",
            "source": "youtube",
            "collected_at": "2026-12-06T10:00:00Z",
            "content": {
                "comments": {
                    "status": "FAILED",
                    "observed_at": "2026-12-06T10:00:00Z",
                    "order": "relevance",
                    "items": [],
                    "error_code": "REQUEST_FAILED",
                }
            },
        }
        self.assertEqual(upsert_comments(col, [obs_fail]), 0)
        loaded = comments_for_items(col, ["item-1"])
        self.assertEqual([c["external_id"] for c in loaded["item-1"]], ["c2", "c1"])
        self.assertEqual(loaded["item-1"][0]["source"], "youtube")


if __name__ == "__main__":
    unittest.main()
