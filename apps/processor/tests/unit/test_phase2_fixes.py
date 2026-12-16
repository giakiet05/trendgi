"""Unit tests for plan v0.9.18 Phase 2 fixes: evidence quota, source diversity, selected_evidence cache, and drift unlock."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from trend_processor.processing.llm_cache import decode_trend, encode_trend
from trend_processor.processing.signals import Member
from trend_processor.processing.topic_analysis import Judgement
from trend_processor.processing.trend_analysis import (
    TrendAnalyzerResult,
    TrendEvidencePost,
    clean_selected_evidence,
)
from trend_processor.steps.analyze_topics import (
    MAX_EVIDENCE_POSTS,
    MAX_RECENT_POSTS,
    MAX_REP_POSTS,
    AnalyzeTopicsStep,
)
from trend_processor.steps.analyze_trends import end_drifted_trends, keep_story_content
from trend_processor.steps.evaluate_trends import (
    episode_evidence,
    is_recent_general_container,
)
from trend_processor.storage.mongo import DOCUMENTS, OBSERVATIONS
from trend_processor.storage.processing import (
    ASSIGNMENTS,
    TOPIC_ANALYSES,
    TOPICS,
    TREND_ANALYSES,
    TREND_OBSERVATIONS,
    TRENDS,
)
from trend_processor.worker.schemas import DetectionParameters

T0 = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)


class _Cursor(list):
    """Minimal Mongo cursor stub supporting sort and limit for unit tests."""

    def sort(self, field: str, direction: int = 1) -> _Cursor:
        """Return rows sorted by field."""

        reverse = direction < 0
        return _Cursor(sorted(self, key=lambda row: row.get(field) or "", reverse=reverse))

    def limit(self, count: int) -> _Cursor:
        """Return the first `count` rows."""

        return _Cursor(self[:count])


class _Collection:
    """Minimal in-memory Mongo collection stub for step helpers."""

    def __init__(self, rows: list[dict] | None = None) -> None:
        self.rows: list[dict] = list(rows or [])
        self.updates: list[tuple[dict, dict]] = []

    def find(
        self,
        query: dict,
        projection: dict | None = None,
        sort: list[tuple[str, int]] | None = None,
        limit: int | None = None,
    ) -> _Cursor:
        """Filter stored rows by exact equality, `$in`, `$ne`, or `$lt`, with optional sort and limit."""

        matched = []
        for row in self.rows:
            ok = True
            for key, expected in query.items():
                val = _nested(row, key)
                if isinstance(expected, dict):
                    if "$in" in expected and val not in expected["$in"]:
                        ok = False
                    if "$ne" in expected and val == expected["$ne"]:
                        ok = False
                    if "$lt" in expected and not (val is not None and val < expected["$lt"]):
                        ok = False
                elif val != expected:
                    ok = False
            if ok:
                matched.append(row)
        cursor = _Cursor(matched)
        if sort:
            for field, direction in reversed(sort):
                cursor = cursor.sort(field, direction)
        if limit is not None:
            cursor = cursor.limit(limit)
        return cursor

    def update_one(self, query: dict, update: dict) -> None:
        """Record an update operation."""

        self.updates.append((query, update))

    def aggregate(self, pipeline: list[dict]) -> list[dict]:
        """Return empty aggregation results by default for unit tests."""

        return []


def _nested(row: dict, dotted: str) -> object:
    """Read a dotted path such as `analysis.on_story` from a dict."""

    cur: object = row
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


class Phase2FixesTests(unittest.TestCase):
    """Verify v0.9.18 Phase 2 invariants across sampling, evidence selection, caching, and drift unlock."""

    def test_topic_input_reserves_uniform_random_samples(self) -> None:
        """Even with 10 representatives and 5 active platforms, at least 8 random samples reach the LLM."""

        rep_ids = [f"rep-{i}" for i in range(10)]
        sample_ids = [f"smp-{i}" for i in range(12)]
        sources = ("facebook", "news", "threads", "tiktok", "youtube")
        assignments = []
        docs = []
        for idx, doc_id in enumerate(rep_ids):
            docs.append({"_id": doc_id, "source": "news", "analysis_text": f"Representative post number {idx} " * 4, "published_at": T0})
        for idx, doc_id in enumerate(sample_ids):
            docs.append({"_id": doc_id, "source": "facebook", "analysis_text": f"Random sample post number {idx} " * 4, "published_at": T0})
        for src in sources:
            for j in range(4):
                doc_id = f"rec-{src}-{j}"
                ts = T0 - timedelta(minutes=j)
                assignments.append({"run_id": "run-1", "topic_id": "t1", "source": src, "document_id": doc_id,
                                    "content_item_id": f"item-{doc_id}", "published_at": ts})
                docs.append({"_id": doc_id, "source": src, "analysis_text": f"Recent post from {src} item {j} " * 4, "published_at": ts})

        db = {ASSIGNMENTS: _Collection(assignments), DOCUMENTS: _Collection(docs), OBSERVATIONS: _Collection()}
        topic = {
            "_id": "t1",
            "size": 1200,
            "sources": {src: 240 for src in sources},
            "keywords": [{"term": "hôn nhân", "weight": 0.5}],
            "representative_document_ids": rep_ids,
            "sample_document_ids": sample_ids,
        }
        topic_input = AnalyzeTopicsStep._input(db, topic, "run-1")
        roles = [p.role for p in topic_input.posts]
        self.assertEqual(len(roles), MAX_EVIDENCE_POSTS)
        self.assertEqual(roles.count("representative"), MAX_REP_POSTS)
        self.assertEqual(roles.count("recent"), MAX_RECENT_POSTS)
        self.assertEqual(roles.count("sample"), MAX_EVIDENCE_POSTS - MAX_REP_POSTS - MAX_RECENT_POSTS)

    def test_episode_evidence_preserves_source_diversity(self) -> None:
        """High-interaction posts from one platform do not crowd out other active platforms."""

        members = [
            Member(published_at=T0 - timedelta(hours=1), source="youtube", channel=f"yt-{i}", document_id=f"yt-{i}", interactions=10000 - i)
            for i in range(15)
        ] + [
            Member(published_at=T0 - timedelta(hours=1), source="news", channel="news-1", document_id="news-1", interactions=None),
            Member(published_at=T0 - timedelta(hours=1), source="threads", channel="th-1", document_id="th-1", interactions=5),
            Member(published_at=T0 - timedelta(hours=1), source="tiktok", channel="tt-1", document_id="tt-1", interactions=10),
            Member(published_at=T0 - timedelta(hours=1), source="facebook", channel="fb-1", document_id="fb-1", interactions=20),
        ]
        picked = episode_evidence(members, episode_start=T0 - timedelta(hours=6), central=[], medians={"youtube": 50.0}, limit=10, context=0)
        for expected in ("news-1", "th-1", "tt-1", "fb-1"):
            self.assertIn(expected, picked)

    def test_clean_selected_evidence_filters_invalid_and_caps_at_five(self) -> None:
        """Only valid 1-based indices with document IDs and non-empty titles survive, deduplicated and capped at 5."""

        posts = [
            TrendEvidencePost(T0, src, f"Post {i}", document_id=f"doc-{i}")
            for i, src in enumerate(("news", "youtube", "tiktok", "facebook", "threads", "news"), start=1)
        ]
        raw = [
            SimpleNamespace(post_index=0, display_title="Out of range low"),
            SimpleNamespace(post_index=99, display_title="Out of range high"),
            SimpleNamespace(post_index=1, display_title="Tin báo chí chính thống"),
            SimpleNamespace(post_index=1, display_title="Duplicate index"),
            SimpleNamespace(post_index=2, display_title="  "),
            SimpleNamespace(post_index=3, display_title="Video TikTok phản ánh sự việc"),
            SimpleNamespace(post_index=4, display_title="Bài đăng Facebook gây chú ý"),
            SimpleNamespace(post_index=5, display_title="Thảo luận nổi bật trên Threads"),
            SimpleNamespace(post_index=6, display_title="Bài báo bổ sung thứ 6"),
        ]
        cleaned = clean_selected_evidence(raw, posts, limit=3)
        self.assertEqual(
            cleaned,
            (
                {"document_id": "doc-1", "source": "news", "display_title": "Tin báo chí chính thống"},
                {"document_id": "doc-3", "source": "tiktok", "display_title": "Video TikTok phản ánh sự việc"},
                {"document_id": "doc-4", "source": "facebook", "display_title": "Bài đăng Facebook gây chú ý"},
            ),
        )

    def test_llm_cache_roundtrips_selected_evidence_and_keep_story_preserves_it(self) -> None:
        """Cached trend results keep `selected_evidence`, and drifted runs retain the prior on-story curation."""

        curated = ({"document_id": "doc-1", "source": "news", "display_title": "Tiêu đề chuẩn"},)
        result = TrendAnalyzerResult(
            description_status="OK",
            development="Diễn biến mới",
            summary="Tóm tắt chuẩn.",
            key_events=("Sự kiện 1",),
            entities=("Thực thể A",),
            recommendations=("[Marketing] Hành động 1",),
            incomplete_reason=None,
            sentiment=Judgement("OK", "POSITIVE", 0.9, {"POSITIVE": 0.9}),
            risk=Judgement("OK", "LOW", 0.95, {"LOW": 0.95}),
            usage={"input_tokens": 100, "cached_tokens": 0, "output_tokens": 50, "reasoning_tokens": 0},
            selected_evidence=curated,
        )
        encoded = encode_trend(result)
        self.assertIsNotNone(encoded)
        decoded = decode_trend(encoded)
        self.assertEqual(decoded.selected_evidence, curated)

        previous = {"summary": "Cũ", "selected_evidence": list(curated), "on_story": "ON_STORY", "analyzed_run_id": "r1"}
        drifted = {"summary": "Lạc đề", "selected_evidence": [{"document_id": "doc-bad", "source": "tiktok", "display_title": "Rác"}],
                   "on_story": "DRIFTED", "analyzed_run_id": "r2"}
        published = keep_story_content(drifted, previous, run_id="r2")
        self.assertEqual(published["selected_evidence"], list(curated))

    def test_end_drifted_trends_unlocks_topic_name_and_requests_reanalysis(self) -> None:
        """Ending a trend on story drift clears `topics.name_lock` and schedules topic re-analysis."""

        trends_col = _Collection([{
            "_id": "tr-1",
            "topic_id": "tp-1",
            "last_run_id": "run-9",
            "status": "STABLE",
            "dismissed_by": None,
            "analysis": {
                "analyzed_run_id": "run-9",
                "on_story": "DRIFTED",
                "on_story_probabilities": {"DRIFTED": 0.92, "ABSORBED": 0.05, "ON_STORY": 0.03},
            },
        }])
        topics_col = _Collection([{"_id": "tp-1", "name_lock": {"name": "Tranh cãi giá phở Thìn Lò Đúc"}}])
        db = {
            TRENDS: trends_col,
            TREND_OBSERVATIONS: _Collection(),
            TOPICS: topics_col,
            TREND_ANALYSES: _Collection(),
        }
        ended = end_drifted_trends(db, run_id="run-9", evaluated_at=T0)
        self.assertEqual(ended, ["tr-1"])
        self.assertEqual(len(topics_col.updates), 1)
        query, update = topics_col.updates[0]
        self.assertEqual(query, {"_id": "tp-1"})
        self.assertEqual(update["$unset"], {"name_lock": ""})
        self.assertIn("reanalyze_requested_at", update["$set"])

    def test_is_recent_general_container_blocks_reused_analysis_and_history(self) -> None:
        """A MIXED former-GENERAL container stays blocked even 6h later when ANALYZE_TOPICS reuses the flipped EVENT analysis."""

        detection = DetectionParameters()
        t_flip = T0 - timedelta(hours=6)
        rows = [
            # Prior GENERAL runs before the flip at t_flip.
            {"topic_id": "showbiz", "evaluated_at": t_flip - timedelta(hours=12), "scope": "GENERAL", "scope_probabilities": {"GENERAL": 0.95}},
            {"topic_id": "showbiz", "evaluated_at": t_flip - timedelta(hours=6), "scope": "GENERAL", "scope_probabilities": {"GENERAL": 0.91}},
            # Flipped to EVENT at t_flip; 6h later at T0, ANALYZE_TOPICS reuses t_flip so evaluated_at-1 looks like EVENT.
            {"topic_id": "showbiz", "evaluated_at": t_flip, "scope": "EVENT", "scope_probabilities": {"EVENT": 0.85}},
            # Genuine EVENT topic with no prior GENERAL analyses.
            {"topic_id": "clean-event", "evaluated_at": t_flip - timedelta(hours=6), "scope": "EVENT", "scope_probabilities": {"EVENT": 0.92}},
            {"topic_id": "clean-event", "evaluated_at": t_flip, "scope": "EVENT", "scope_probabilities": {"EVENT": 0.94}},
        ]
        db = {TOPIC_ANALYSES: _Collection(rows)}
        # At T0 with reused analyzed_at=t_flip, must still recognize showbiz as a recent GENERAL container.
        self.assertTrue(is_recent_general_container(db, "showbiz", T0, t_flip, detection))
        # Even if re-analyzed fresh at T0 (analyzed_at=T0), >= 2 of last 5 prior analyses were GENERAL -> still True.
        self.assertTrue(is_recent_general_container(db, "showbiz", T0, T0, detection))
        # Clean EVENT topic is never blocked.
        self.assertFalse(is_recent_general_container(db, "clean-event", T0, t_flip, detection))


if __name__ == "__main__":
    unittest.main()
