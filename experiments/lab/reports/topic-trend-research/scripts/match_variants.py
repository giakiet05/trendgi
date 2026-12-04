"""Improved cross-run topic matching variants (Family 4) for lab experiments.

Addresses three failure modes observed in `ecco-small-events/REPORT.md` and `topic-rematch`:
    1. Container swallowing via `join_split_clusters`: adding a tighter centered-cosine + lexical
       TF-IDF centroid gate prevents distinct sub-events from being pulled back into broad containers
       while still re-unifying genuine splits of large events (BIGBANG, Organ Donation).
    2. Container ID hijacking: requiring either substantial topic-side coverage (`min_topic_share`)
       OR strong centered-centroid alignment (`match_min_cos`) stops a newly-emerged small event
       from inheriting the container's ID and history.
    3. Re-connection across 1-run gaps / centroid fallback: when a small cluster temporarily drops
       to outlier for 1–2 runs and reappears with mostly new posts, centered-centroid + lexical
       matching reconnects it to its recent topic instead of opening a duplicate trend.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import datetime, timedelta
import resource
import time

import numpy as np
from scipy import sparse

from trend_processor.lab import apply_overrides
from trend_processor.processing.clustering import normalize
from trend_processor.processing.matching import (
    Match,
    centred,
    guard_merged_clusters,
    item_owners,
    new_topic_id,
    shared_item_pairs,
)
from trend_processor.worker.schemas import DetectionParameters

from harness import (
    ECCO_WATCH_STAMPS,
    FlatCorpus,
    RunSpec,
    SeriesOutput,
    _TopicRecord,
    _TrendRecord,
    renumber_by_size,
    simulate_trend_step,
)
from trend_scoring import RunResult, StoredTrend


@dataclass(frozen=True)
class SmartMatchConfig:
    """Parameters for hybrid-verified cross-run matching."""

    min_overlap: float = 0.20
    # One-to-one continuation guard: accept pair if shared/|T| >= min_topic_share OR
    # (centred_cos >= match_min_cos AND lex_cos >= match_min_lex_cos).
    min_topic_share: float = 0.0
    match_min_cos: float | None = None
    match_min_lex_cos: float | None = None
    # Split-join rule: None disables joins.
    join_min_overlap: float | None = 0.50
    join_min_cos: float | None = 0.55
    join_min_lex_cos: float | None = None
    # Centroid+lexical fallback for unmatched clusters (e.g. reappearing after 1-run outlier dip or rapid new-post turnover).
    fallback_max_gap_hours: int = 0
    fallback_min_cos: float = 0.78
    fallback_min_lex_cos: float = 0.35
    # Merge guard.
    guard_min_items: int = 30
    guard_min_share: float = 0.30
    guard_trend_min_items: int = 0
    guard_drop_remnant_below: int = 0
    max_item_age_hours: int = 720


def smart_match_clusters(
    cluster_items: Mapping[int, Set[str]],
    topic_items: Mapping[str, Set[str]],
    *,
    cluster_centroids: Mapping[int, np.ndarray],
    topic_centroids: Mapping[str, np.ndarray],
    window_mean: np.ndarray,
    cluster_lex: Mapping[int, np.ndarray] | None,
    topic_lex: Mapping[str, np.ndarray] | None,
    topic_age_hours: Mapping[str, float],
    recency: Mapping[str, str],
    run_id: str,
    cfg: SmartMatchConfig,
) -> list[Match]:
    """Match clusters to existing topics using shared items + centered-centroid/lexical verification.

    Args:
        cluster_items: Content item IDs per cluster label.
        topic_items: Content item IDs per live candidate topic at its latest appearance.
        cluster_centroids: L2-normalized raw embedding centroid per cluster label.
        topic_centroids: L2-normalized raw embedding centroid per live topic.
        window_mean: Mean embedding vector of the current run (for centering cosines).
        cluster_lex: Optional L2-normalized TF-IDF centroid per cluster label (in shared vocab or dict).
        topic_lex: Optional L2-normalized TF-IDF centroid per live topic.
        topic_age_hours: Hours since each candidate topic was last seen.
        recency: Sortable recency key per live topic.
        run_id: Current run ID for deterministic new topic UUIDs.
        cfg: `SmartMatchConfig`.

    Returns:
        One `Match` per cluster label, sorted by label.
    """

    labels = sorted(cluster_items)
    pairs = shared_item_pairs(cluster_items, topic_items, min_overlap=cfg.min_overlap, recency=recency)
    c_cen = {lbl: centred(cluster_centroids[lbl], window_mean) for lbl in labels}
    t_cen = {tid: centred(topic_centroids[tid], window_mean) for tid in topic_centroids}

    chosen: dict[int, str] = {}
    primary: dict[str, int] = {}
    score_of: dict[tuple[int, str], float] = {}

    for count, overlap, label, topic_id in pairs:
        score_of[(label, topic_id)] = overlap
        if label in chosen or topic_id in primary:
            continue
        if cfg.min_topic_share > 0.0:
            t_share = count / max(len(topic_items[topic_id]), 1)
            if t_share < cfg.min_topic_share:
                if cfg.match_min_cos is None and cfg.match_min_lex_cos is None:
                    continue
                cos = float(c_cen[label] @ t_cen[topic_id]) if topic_id in t_cen else 0.0
                if cfg.match_min_cos is not None and cos < cfg.match_min_cos:
                    continue
                if cfg.match_min_lex_cos is not None and cluster_lex is not None and topic_lex is not None:
                    lcos = _lex_dot(cluster_lex.get(label), topic_lex.get(topic_id))
                    if lcos < cfg.match_min_lex_cos:
                        continue
        elif cfg.match_min_cos is not None:
            cos = float(c_cen[label] @ t_cen[topic_id]) if topic_id in t_cen else 0.0
            if cos < cfg.match_min_cos:
                continue
        chosen[label] = topic_id
        primary[topic_id] = label

    # Split-join pass with centered embedding + optional lexical centroid guard.
    joins: dict[int, str] = {}
    if cfg.join_min_overlap:
        run_mean = np.mean(np.stack([cluster_centroids[lbl] for lbl in labels]), axis=0) if labels else window_mean
        for _count, overlap, label, topic_id in pairs:
            if label in chosen or label in joins or topic_id not in primary or overlap < cfg.join_min_overlap:
                continue
            p_lbl = primary[topic_id]
            if cfg.join_min_cos is not None:
                cos = float(centred(cluster_centroids[label], run_mean) @ centred(cluster_centroids[p_lbl], run_mean))
                if cos < cfg.join_min_cos:
                    continue
            if cfg.join_min_lex_cos is not None and cluster_lex is not None:
                lcos = _lex_dot(cluster_lex.get(label), cluster_lex.get(p_lbl))
                if lcos < cfg.join_min_lex_cos:
                    continue
            joins[label] = topic_id

    # Optional centroid+lexical fallback for unmatched clusters against recently-absent unused topics.
    if cfg.fallback_max_gap_hours > 0:
        unmatched_labels = [lbl for lbl in labels if lbl not in chosen and lbl not in joins]
        unused_topics = [
            tid for tid in topic_centroids
            if tid not in primary and topic_age_hours.get(tid, 1e9) <= cfg.fallback_max_gap_hours
        ]
        fb_pairs: list[tuple[float, int, str]] = []
        for lbl in unmatched_labels:
            for tid in unused_topics:
                cos = float(c_cen[lbl] @ t_cen[tid])
                if cos < cfg.fallback_min_cos:
                    continue
                if cfg.fallback_min_lex_cos > 0.0 and cluster_lex is not None and topic_lex is not None:
                    lcos = _lex_dot(cluster_lex.get(lbl), topic_lex.get(tid))
                    if lcos < cfg.fallback_min_lex_cos:
                        continue
                fb_pairs.append((cos, lbl, tid))
        fb_pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
        for cos, lbl, tid in fb_pairs:
            if lbl not in chosen and tid not in primary:
                chosen[lbl] = tid
                primary[tid] = lbl
                score_of[(lbl, tid)] = cos

    matches: list[Match] = []
    for label in labels:
        tid = chosen.get(label) or joins.get(label)
        if tid is None:
            matches.append(Match(label, new_topic_id(run_id, label), None))
        else:
            matches.append(Match(label, tid, score_of.get((label, tid), 0.0), joined=label in joins))
    return matches


def _lex_dot(a: dict[str, float] | None, b: dict[str, float] | None) -> float:
    """Compute cosine dot product between two sparse term->weight dictionaries."""

    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return float(sum(w * b[t] for t, w in a.items() if t in b))


def _top_term_dict(docs_tokens: Sequence[str | None], top_n: int = 30) -> dict[str, float]:
    """Compute a lightweight L2-normalized top-term frequency vector from stored keyword tokens."""

    counts: Counter[str] = Counter()
    for encoded in docs_tokens:
        if not encoded:
            continue
        for part in encoded.split():
            if part != "|":
                counts[part] += 1
    if not counts:
        return {}
    top = counts.most_common(top_n)
    norm = float(np.sqrt(sum(c * c for _, c in top)))
    return {t: c / norm for t, c in top} if norm > 0 else {}


def run_smart_series(
    corpus: FlatCorpus,
    *,
    seed: int,
    cluster_fn: Callable[[FlatCorpus, RunSpec, int], np.ndarray],
    match_cfg: SmartMatchConfig = SmartMatchConfig(),
    det_params: DetectionParameters | None = None,
    namespace: str = "smart",
    ecco_items: frozenset[str] = frozenset(),
) -> SeriesOutput:
    """Run a 59-run series with custom clustering and `smart_match_clusters` + exact trend detection."""

    t0 = time.perf_counter()
    params = apply_overrides(corpus.base_parameters, {"seed": seed, "topic_namespace": namespace})
    det = det_params or DetectionParameters()

    topics: dict[str, _TopicRecord] = {}
    topic_lex: dict[str, dict[str, float]] = {}
    open_trends: dict[str, _TrendRecord] = {}
    ended_trends: dict[str, _TrendRecord] = {}
    all_stored: list[StoredTrend] = []
    run_results: list[RunResult] = []
    open_trends_by_run: list[dict[str, str]] = []
    active_units_per_run: list[int] = []
    ecco_watch: dict[str, list[str]] = {}

    need_lex = (
        (match_cfg.join_min_lex_cos is not None)
        or (match_cfg.match_min_lex_cos is not None)
        or (match_cfg.fallback_max_gap_hours > 0 and match_cfg.fallback_min_lex_cos > 0)
    )

    for run in corpus.runs:
        raw_labels = cluster_fn(corpus, run, seed)
        labels = renumber_by_size(raw_labels)
        kept = run.kept_indices
        win_mean = corpus.embeddings[list(kept)].mean(axis=0).astype(np.float32) if kept else np.zeros(1024, dtype=np.float32)

        cluster_doc_indices: dict[int, list[int]] = defaultdict(list)
        for pos, lbl in enumerate(labels):
            if lbl >= 0:
                cluster_doc_indices[int(lbl)].append(kept[pos])

        stamp = run.evaluated_at.strftime("%Y-%m-%dT%H:%M")
        if ecco_items and stamp in ECCO_WATCH_STAMPS:
            hits = Counter()
            sizes = {lbl: len(idxs) for lbl, idxs in cluster_doc_indices.items()}
            for lbl, idxs in cluster_doc_indices.items():
                for i in idxs:
                    if corpus.docs[i].content_item_id in ecco_items:
                        hits[lbl] += 1
            ecco_watch[stamp] = [f"{c}/{sizes[lbl]}" for lbl, c in hits.most_common(2)]

        cluster_items = {
            lbl: frozenset(corpus.docs[i].content_item_id for i in idxs)
            for lbl, idxs in cluster_doc_indices.items()
        }
        centroids = {
            lbl: normalize(corpus.embeddings[idxs].mean(axis=0))
            for lbl, idxs in cluster_doc_indices.items()
        }
        c_lex = (
            {lbl: _top_term_dict([corpus.docs[i].keyword_tokens for i in idxs]) for lbl, idxs in cluster_doc_indices.items()}
            if need_lex else None
        )

        since = run.evaluated_at - timedelta(hours=match_cfg.max_item_age_hours)
        live = [tid for tid, rec in topics.items() if rec.last_seen_at >= since]
        topic_items = {tid: topics[tid].items for tid in live}
        topic_cents = {tid: topics[tid].centroid for tid in live}
        topic_ages = {tid: (run.evaluated_at - topics[tid].last_seen_at).total_seconds() / 3600.0 for tid in live}
        recency = {tid: f"{topics[tid].last_run_idx:04d}" for tid in live}

        matches = smart_match_clusters(
            cluster_items,
            topic_items,
            cluster_centroids=centroids,
            topic_centroids=topic_cents,
            window_mean=win_mean,
            cluster_lex=c_lex,
            topic_lex={tid: topic_lex[tid] for tid in live if tid in topic_lex} if need_lex else None,
            topic_age_hours=topic_ages,
            recency=recency,
            run_id=run.run_id,
            cfg=match_cfg,
        )
        chosen = {m.label: m.topic_id for m in matches}
        guarded = guard_merged_clusters(
            cluster_items,
            topic_items,
            chosen,
            recency=recency,
            min_items=match_cfg.guard_min_items,
            min_share=match_cfg.guard_min_share,
            trending=set(open_trends) if match_cfg.guard_trend_min_items > 0 else frozenset(),
            trend_min_items=match_cfg.guard_trend_min_items,
        )

        topic_of_doc: dict[int, str] = {}
        topic_of_item: dict[str, str] = {}
        members_items: dict[str, set[str]] = defaultdict(set)
        members_indices: dict[str, list[int]] = defaultdict(list)
        for lbl, idxs in cluster_doc_indices.items():
            moved = guarded.get(lbl, {})
            default_tid = chosen[lbl]
            # Optionally drop tiny residual remnants left behind by the merge guard to prevent 0-baseline FPs.
            remnant_count = sum(1 for doc_idx in idxs if corpus.docs[doc_idx].content_item_id not in moved)
            drop_remnant = bool(moved) and match_cfg.guard_drop_remnant_below > 0 and remnant_count < match_cfg.guard_drop_remnant_below
            for doc_idx in idxs:
                item_id = corpus.docs[doc_idx].content_item_id
                if item_id in moved:
                    tid = moved[item_id]
                elif drop_remnant:
                    continue
                else:
                    tid = default_tid
                topic_of_doc[doc_idx] = tid
                topic_of_item[item_id] = tid
                members_items[tid].add(item_id)
                members_indices[tid].append(doc_idx)

        for tid, item_set in members_items.items():
            cent = normalize(corpus.embeddings[members_indices[tid]].mean(axis=0))
            topics[tid] = _TopicRecord(frozenset(item_set), run.evaluated_at, run.index, cent)
            if need_lex:
                topic_lex[tid] = _top_term_dict([corpus.docs[i].keyword_tokens for i in members_indices[tid]])

        present_items = frozenset(corpus.docs[i].content_item_id for i in run.present_indices)
        run_results.append(RunResult(run.run_id, run.evaluated_at, present_items, topic_of_item))
        active_units_per_run.append(len(members_items))

        topic_last_seen = {tid: rec.last_seen_at for tid, rec in topics.items()}
        open_snap = simulate_trend_step(
            run=run,
            corpus=corpus,
            topic_of_doc=topic_of_doc,
            topic_last_seen=topic_last_seen,
            open_trends=open_trends,
            ended_trends=ended_trends,
            all_stored=all_stored,
            params=params,
            det_params=det,
            namespace=namespace,
        )
        open_trends_by_run.append(open_snap)

    elapsed = round(time.perf_counter() - t0, 2)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    return SeriesOutput(
        seed=seed,
        run_results=run_results,
        stored_trends=all_stored,
        open_trends_by_run=open_trends_by_run,
        active_units_per_run=active_units_per_run,
        total_units_created=len(topics),
        cluster_sizes_ecco_watch=ecco_watch,
        runtime_seconds=elapsed,
        peak_rss_mb=rss_mb,
    )
