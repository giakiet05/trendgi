"""Unit tests for `match_variants.py`: anti-hijacking, lexical join guard, and gap reconnection."""

from __future__ import annotations

import sys

import numpy as np

sys.path.insert(0, "/work/scripts")
sys.path.insert(0, "/gt")

from match_variants import SmartMatchConfig, smart_match_clusters  # noqa: E402


def test_prevents_small_event_from_hijacking_container_id() -> None:
    """A 50-item event carrying 15 items of a 200-item container starts a new topic when centroid diverges."""

    rng = np.random.default_rng(1)
    win_mean = np.zeros(16, dtype=np.float32)
    c_container = np.zeros(16, dtype=np.float32)
    c_container[0] = 1.0
    c_event = np.zeros(16, dtype=np.float32)
    c_event[1] = 1.0

    topic_items = {"container_t": {f"d{i}" for i in range(200)}}
    cluster_items = {
        0: {f"d{i}" for i in range(15)} | {f"e{i}" for i in range(35)},  # 15/50 = 30% of cluster, 7.5% of topic
    }
    cfg = SmartMatchConfig(min_overlap=0.2, min_topic_share=0.25, match_min_cos=0.55)
    matches = smart_match_clusters(
        cluster_items,
        topic_items,
        cluster_centroids={0: c_event},
        topic_centroids={"container_t": c_container},
        window_mean=win_mean,
        cluster_lex=None,
        topic_lex=None,
        topic_age_hours={"container_t": 6.0},
        recency={"container_t": "0001"},
        run_id="run-2",
        cfg=cfg,
    )
    assert len(matches) == 1
    assert matches[0].topic_id != "container_t"
    assert matches[0].is_new


def test_lexical_join_guard_separates_distinct_event_but_joins_same_story() -> None:
    """Split-join merges parts sharing lexical terms while refusing to swallow a lexically distinct event."""

    win_mean = np.zeros(16, dtype=np.float32)
    base = np.zeros(16, dtype=np.float32)
    base[0] = 1.0
    near_same = base.copy()
    near_same[1] = 0.3
    near_same /= np.linalg.norm(near_same)
    near_diff = base.copy()
    near_diff[2] = 0.5
    near_diff /= np.linalg.norm(near_diff)

    other = np.zeros(16, dtype=np.float32)
    other[5] = 1.0
    other2 = np.zeros(16, dtype=np.float32)
    other2[6] = 1.0
    topic_items = {"t1": {f"a{i}" for i in range(120)} | {f"b{i}" for i in range(40)} | {f"c{i}" for i in range(40)}}
    cluster_items = {
        0: {f"a{i}" for i in range(120)},  # continues t1
        1: {f"b{i}" for i in range(40)},   # same story split
        2: {f"c{i}" for i in range(40)},   # distinct event inside container
        3: {f"x{i}" for i in range(60)},   # unrelated cluster
        4: {f"y{i}" for i in range(60)},   # unrelated cluster
    }
    c_lex = {
        0: {"bigbang": 0.8, "concert": 0.6},
        1: {"bigbang": 0.7, "stage": 0.7},
        2: {"ecco": 0.9, "giai_the": 0.4},
        3: {"football": 1.0},
        4: {"weather": 1.0},
    }
    cfg = SmartMatchConfig(min_overlap=0.2, join_min_overlap=0.5, join_min_cos=0.4, join_min_lex_cos=0.25)
    matches = smart_match_clusters(
        cluster_items,
        topic_items,
        cluster_centroids={0: base, 1: near_same, 2: near_diff, 3: other, 4: other2},
        topic_centroids={"t1": base},
        window_mean=win_mean,
        cluster_lex=c_lex,
        topic_lex={"t1": c_lex[0]},
        topic_age_hours={"t1": 6.0},
        recency={"t1": "0001"},
        run_id="run-2",
        cfg=cfg,
    )
    by_lbl = {m.label: m for m in matches}
    assert by_lbl[0].topic_id == "t1"
    assert by_lbl[1].topic_id == "t1" and by_lbl[1].joined
    assert by_lbl[2].topic_id != "t1" and by_lbl[2].is_new


def test_fallback_reconnects_after_one_run_gap() -> None:
    """An unmatched reappearing small event reconnects to its prior topic within the gap window."""

    win_mean = np.zeros(16, dtype=np.float32)
    c = np.zeros(16, dtype=np.float32)
    c[3] = 1.0
    cfg = SmartMatchConfig(min_overlap=0.2, fallback_max_gap_hours=24, fallback_min_cos=0.75, fallback_min_lex_cos=0.35)
    matches = smart_match_clusters(
        cluster_items={0: {f"new_{i}" for i in range(25)}},
        topic_items={"old_event": {f"old_{i}" for i in range(25)}},
        cluster_centroids={0: c},
        topic_centroids={"old_event": c},
        window_mean=win_mean,
        cluster_lex={0: {"learjet": 0.9, "roi": 0.4}},
        topic_lex={"old_event": {"learjet": 0.85, "roi": 0.5}},
        topic_age_hours={"old_event": 12.0},
        recency={"old_event": "0001"},
        run_id="run-3",
        cfg=cfg,
    )
    assert matches[0].topic_id == "old_event"
    assert not matches[0].is_new


def test_lexical_continuation_guard_blocks_similar_embedding_hijack() -> None:
    """A small event with similar embedding but low lexical overlap and low topic share cannot hijack a container ID."""

    win_mean = np.zeros(16, dtype=np.float32)
    c_container = np.zeros(16, dtype=np.float32)
    c_container[0] = 1.0
    c_event = np.zeros(16, dtype=np.float32)
    c_event[0] = 0.90
    c_event[1] = 0.435

    topic_items = {"diplomacy_t": {f"d{i}" for i in range(110)}}
    cluster_items = {0: {f"d{i}" for i in range(12)} | {f"l{i}" for i in range(16)}}  # 12/110 = 11% of topic
    cfg = SmartMatchConfig(min_overlap=0.2, min_topic_share=0.30, match_min_cos=0.78, match_min_lex_cos=0.40)
    matches = smart_match_clusters(
        cluster_items,
        topic_items,
        cluster_centroids={0: c_event},
        topic_centroids={"diplomacy_t": c_container},
        window_mean=win_mean,
        cluster_lex={0: {"quoc_hoi_lao": 0.9, "ngoai_giao": 0.2}},
        topic_lex={"diplomacy_t": {"thu_tuong": 0.8, "ngoai_giao": 0.6}},
        topic_age_hours={"diplomacy_t": 6.0},
        recency={"diplomacy_t": "0001"},
        run_id="run-55",
        cfg=cfg,
    )
    assert len(matches) == 1
    assert matches[0].topic_id != "diplomacy_t"
    assert matches[0].is_new


def test_hard_min_topic_share_blocks_hijack_without_cos_override() -> None:
    """When min_topic_share is set without cos/lex override, low topic-side share is rejected unconditionally."""

    win_mean = np.zeros(16, dtype=np.float32)
    same = np.zeros(16, dtype=np.float32)
    same[0] = 1.0
    topic_items = {"container_t": {f"d{i}" for i in range(110)}}
    cluster_items = {0: {f"d{i}" for i in range(15)} | {f"e{i}" for i in range(15)}}  # 15/110 = 13.6% < 25%
    cfg = SmartMatchConfig(min_overlap=0.2, min_topic_share=0.25)
    matches = smart_match_clusters(
        cluster_items,
        topic_items,
        cluster_centroids={0: same},
        topic_centroids={"container_t": same},
        window_mean=win_mean,
        cluster_lex=None,
        topic_lex=None,
        topic_age_hours={"container_t": 6.0},
        recency={"container_t": "0001"},
        run_id="run-56",
        cfg=cfg,
    )
    assert len(matches) == 1
    assert matches[0].topic_id != "container_t"
    assert matches[0].is_new


if __name__ == "__main__":
    test_prevents_small_event_from_hijacking_container_id()
    test_hard_min_topic_share_blocks_hijack_without_cos_override()
    test_lexical_continuation_guard_blocks_similar_embedding_hijack()
    test_lexical_join_guard_separates_distinct_event_but_joins_same_story()
    test_fallback_reconnects_after_one_run_gap()
    print("ALL MATCH VARIANT TESTS PASSED")
