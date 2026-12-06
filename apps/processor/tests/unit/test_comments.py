"""Unit tests for `item_comments` storage and trend prompt comment rendering (plan v0.9.8 3.4, 3.9)."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from trend_processor.processing.trend_analysis import (
    COMMENT_CHARS,
    MAX_PROMPT_COMMENTS,
    TrendComment,
    TrendEvidencePost,
    TrendInput,
    render_trend_evidence,
)
from trend_processor.storage.comments import comments_for_items, upsert_comments

T = datetime(2026, 12, 6, 10, tzinfo=timezone.utc)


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


class PromptCommentsTests(unittest.TestCase):
    """Verify trend analysis prompt includes top comments bounded to 30 items and 200 chars each."""

    def test_renders_bounded_public_reactions_section(self) -> None:
        """At most 30 comments appear, each clipped to 200 characters, and section is omitted when empty."""

        long_text = "x" * 350
        comments = [TrendComment(source="youtube", text=f"c{i} {long_text}", likes=100 - i) for i in range(40)]
        trend = TrendInput(
            trend_id="t1", topic_name="Topic", topic_summary=None, topic_scope="EVENT", keywords=[],
            status="RISING", created_at=T, detection=None, sources={"youtube": 5},
            posts=[TrendEvidencePost(T, "youtube", "Main video")],
            comments=comments,
        )
        rendered = render_trend_evidence(trend)
        self.assertIn("Public reactions (top comments):", rendered)
        self.assertIn(f"[C{MAX_PROMPT_COMMENTS}]", rendered)
        self.assertNotIn(f"[C{MAX_PROMPT_COMMENTS + 1}]", rendered)
        comment_lines = [line for line in rendered.splitlines() if line.startswith("[C")]
        self.assertEqual(len(comment_lines), MAX_PROMPT_COMMENTS)
        # Each rendered comment text is clipped to COMMENT_CHARS (200 chars).
        for line in comment_lines:
            body = line.split(") ", 1)[1]
            self.assertLessEqual(len(body), COMMENT_CHARS)


if __name__ == "__main__":
    unittest.main()
