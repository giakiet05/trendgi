"""Lab 3.15: Seed-only vs Full clustering and simulated keyword TTL trade-off on the 66k corpus.

Reads the 59 evaluation windows of `bt-66k-v09-valley-carve` (or `bt-66k-v08-episode`) and
cached `e5-large` embeddings + `keyword_tokens` from MongoDB strictly read-only, replays the
production v0.9 `valley_carve` clustering (`graph_clustering` + `merge_repeated_story_fragments`)
and SmartMatch guards (`min_topic_share=0.25`, `join_min_cos=0.55`, `join_min_lex_cos=0.30`,
`guard_drop_remnant_below=15`) in memory across 5 scenarios (`seed_only`, `ttl_24h`, `ttl_72h`,
`ttl_7d`, `full`) in parallel, and scores every scenario with `trend_scoring.py`.

Zero LLM calls, zero DB writes.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import numpy as np

from trend_processor.config import Settings
from trend_processor.processing.clustering import normalize
from trend_processor.processing.graph_clustering import (
    ValleyCarveConfig,
    build_hybrid_knn_graph,
    build_run_features,
    valley_carve_cluster,
)
from trend_processor.processing.matching import (
    guard_merged_clusters,
    match_by_shared_items,
    top_term_weights,
)
from trend_processor.processing.story_fragments import merge_repeated_story_fragments
from trend_processor.storage.mongo import connect
from trend_processor.storage.processing import selected_documents


BASE_SERIES = "bt-66k-v09-valley-carve"
EMBEDDING_IDENTITY_KEY = "597763011bd251f5"
TTL_BURST_MIN_POSTS = 3
TTL_BURST_WINDOW_HOURS = 24
SEED = 42

# Production SmartMatch guard settings promoted in ADR-0042 / PR #134.
MATCH_MIN_OVERLAP = 0.2
MATCH_MIN_TOPIC_SHARE = 0.25
JOIN_MIN_OVERLAP = 0.5
JOIN_MIN_COS = 0.55
JOIN_MIN_LEX_COS = 0.30
GUARD_MIN_ITEMS = 30
GUARD_MIN_SHARE = 0.3
GUARD_DROP_REMNANT_BELOW = 15


@dataclass(frozen=True)
class RunMeta:
    """Metadata and kept documents of one backtest evaluation window."""

    run_id: str
    evaluated_at: datetime
    doc_ids: tuple[str, ...]
    item_ids: tuple[str, ...]


@dataclass(frozen=True)
class ScenarioSpec:
    """One TTL/scope filtering scenario evaluated across all 59 windows."""

    name: str
    ttl_hours: int | None  # None => seed_only, -1 => full (unlimited), >0 => simulated TTL hours


SCENARIOS: tuple[ScenarioSpec, ...] = (
    ScenarioSpec("seed_only", None),
    ScenarioSpec("ttl_24h", 24),
    ScenarioSpec("ttl_72h", 72),
    ScenarioSpec("ttl_7d", 168),
    ScenarioSpec("full", -1),
)


# Read-only shared globals populated once before fork() so Linux copy-on-write shares vectors/texts.
_SHARED_CORPUS: dict[str, Any] = {}
_SHARED_GT_SCRIPTS: str = ""
_SHARED_LABELS: dict[str, Any] = {}
_SHARED_EXPECTATIONS: dict[str, Any] = {}


def parse_args() -> argparse.Namespace:
    """Parse CLI arguments for the read-only lab runner."""

    parser = argparse.ArgumentParser(description="Run Lab 3.15 (seed-only vs full & simulated TTL on valley_carve).")
    parser.add_argument("--gt-scripts", type=Path, required=True, help="Path to experiments/ground-truth directory.")
    parser.add_argument("--labels-dir", type=Path, required=True, help="Path to sets/trend-labels-20261127 directory.")
    parser.add_argument("--output", type=Path, required=True, help="Output JSON file path.")
    parser.add_argument("--series", default=BASE_SERIES, help="Reference backtest series name.")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker processes (default 4).")
    return parser.parse_args()


def load_corpus_from_mongo(series_name: str) -> dict[str, Any]:
    """Load all 59 runs, kept texts, keyword_tokens, discovery scopes and cached e5-large vectors (read-only)."""

    settings = Settings.from_env()
    with connect(settings.mongo) as client:
        db = client[settings.mongo.database]
        series = db["backtest_series"].find_one({"name": series_name}, {"run_ids": 1})
        if not series or not series.get("run_ids"):
            raise RuntimeError(f"Backtest series {series_name!r} not found")
        run_ids = list(series["run_ids"])
        raw_runs = list(
            db["pipeline_runs"]
            .find({"_id": {"$in": run_ids}}, {"evaluated_at": 1, "parameters": 1})
            .sort("evaluated_at", 1)
        )

        runs: list[RunMeta] = []
        doc_text: dict[str, str] = {}
        doc_tokens: dict[str, str | None] = {}
        all_doc_ids: set[str] = set()
        all_item_ids: set[str] = set()

        for rr in raw_runs:
            rid = rr["_id"]
            ev = rr["evaluated_at"]
            if ev.tzinfo is None:
                ev = ev.replace(tzinfo=timezone.utc)
            docs = selected_documents(db, rid, kept_only=True, with_text=True)
            dids = []
            cids = []
            for d in docs:
                dids.append(d.id)
                cids.append(d.content_item_id)
                all_doc_ids.add(d.id)
                all_item_ids.add(d.content_item_id)
                if d.id not in doc_text:
                    doc_text[d.id] = d.text
                    doc_tokens[d.id] = d.keyword_tokens
            runs.append(RunMeta(run_id=rid, evaluated_at=ev, doc_ids=tuple(dids), item_ids=tuple(cids)))

        item_pub: dict[str, datetime] = {}
        item_source: dict[str, str] = {}
        for row in db["content_items"].find(
            {"_id": {"$in": list(all_item_ids)}},
            {"published_at": 1, "source": 1},
        ):
            pub = row["published_at"]
            if pub.tzinfo is None:
                pub = pub.replace(tzinfo=timezone.utc)
            item_pub[row["_id"]] = pub
            item_source[row["_id"]] = row.get("source", "unknown")

        obs_scopes: dict[str, set[str]] = defaultdict(set)
        obs_queries: dict[str, set[str]] = defaultdict(set)
        for row in db["item_observations"].find(
            {"content_item_id": {"$in": list(all_item_ids)}},
            {"content_item_id": 1, "discovery": 1},
        ):
            cid = row["content_item_id"]
            disc = row.get("discovery") or {}
            scope = disc.get("scope")
            if scope:
                obs_scopes[cid].add(scope)
            query = disc.get("query")
            if query:
                obs_queries[cid].add(query)

        is_seed: dict[str, bool] = {}
        item_queries: dict[str, tuple[str, ...]] = {}
        query_posts: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
        for cid in all_item_ids:
            seed = "seed" in obs_scopes.get(cid, set())
            is_seed[cid] = seed
            qs = tuple(sorted(obs_queries.get(cid, set())))
            item_queries[cid] = qs
            if not seed:
                pub = item_pub[cid]
                for q in qs:
                    query_posts[q].append((pub, cid))

        vec_ids = [f"{did}:{EMBEDDING_IDENTITY_KEY}" for did in all_doc_ids]
        vectors: dict[str, np.ndarray] = {}
        batch_size = 5000
        for offset in range(0, len(vec_ids), batch_size):
            batch = vec_ids[offset : offset + batch_size]
            for row in db["document_embeddings"].find(
                {"_id": {"$in": batch}},
                {"document_id": 1, "vector": 1},
            ):
                vectors[row["document_id"]] = np.frombuffer(row["vector"], dtype=np.float32).copy()

    missing = len(all_doc_ids) - len(vectors)
    if missing > 0:
        raise RuntimeError(f"Missing {missing} cached embeddings for {EMBEDDING_IDENTITY_KEY}")

    bt_start = runs[0].evaluated_at
    query_t0_burst: dict[str, datetime] = {}
    for q, pairs in query_posts.items():
        pubs = sorted(p for p, _ in pairs)
        in_bt = [p for p in pubs if p >= bt_start] or pubs
        chosen = in_bt[0]
        for idx, p in enumerate(in_bt):
            limit = p + timedelta(hours=TTL_BURST_WINDOW_HOURS)
            count = 0
            for x in in_bt[idx:]:
                if x <= limit:
                    count += 1
                else:
                    break
            if count >= TTL_BURST_MIN_POSTS:
                chosen = p
                break
        query_t0_burst[q] = chosen

    return {
        "runs": runs,
        "doc_text": doc_text,
        "doc_tokens": doc_tokens,
        "item_pub": item_pub,
        "item_source": item_source,
        "is_seed": is_seed,
        "item_queries": item_queries,
        "query_t0_burst": query_t0_burst,
        "vectors": vectors,
    }


def allowed_items_for_scenario(corpus: dict[str, Any], ttl_hours: int | None) -> set[str]:
    """Return the set of content_item_ids kept by a seed/TTL rule."""

    is_seed: dict[str, bool] = corpus["is_seed"]
    if ttl_hours == -1:
        return set(is_seed.keys())
    allowed = {cid for cid, seed in is_seed.items() if seed}
    if ttl_hours is None:
        return allowed
    t0_map: dict[str, datetime] = corpus["query_t0_burst"]
    item_pub: dict[str, datetime] = corpus["item_pub"]
    item_queries: dict[str, tuple[str, ...]] = corpus["item_queries"]
    delta = timedelta(hours=ttl_hours)
    for cid, seed in is_seed.items():
        if seed:
            continue
        pub = item_pub[cid]
        for q in item_queries[cid]:
            t0 = t0_map.get(q)
            if t0 is not None and pub <= t0 + delta:
                allowed.add(cid)
                break
    return allowed


def run_scenario(spec: ScenarioSpec) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    """Replay production valley_carve + subtrend-dedup + SmartMatch across all 59 windows for one scenario."""

    if _SHARED_GT_SCRIPTS not in sys.path:
        sys.path.insert(0, _SHARED_GT_SCRIPTS)
    from trend_scoring import RunResult, score_series

    corpus = _SHARED_CORPUS
    labels_map = _SHARED_LABELS
    expectations = _SHARED_EXPECTATIONS
    t_start = time.perf_counter()

    allowed = allowed_items_for_scenario(corpus, spec.ttl_hours)
    vectors: dict[str, np.ndarray] = corpus["vectors"]
    doc_text: dict[str, str] = corpus["doc_text"]
    doc_tokens: dict[str, str | None] = corpus["doc_tokens"]
    is_seed: dict[str, bool] = corpus["is_seed"]
    vc_cfg = ValleyCarveConfig()

    topic_items: dict[str, set[str]] = {}
    topic_recency: dict[str, str] = {}

    run_results_all = []
    run_results_seed = []
    per_run_assignments: list[dict[str, Any]] = []

    cluster_kw_shares: list[float] = []
    keyword_only_clusters_total = 0
    over_50_kw_clusters_total = 0
    total_clusters_all_runs = 0
    total_docs_all_runs = 0
    total_outliers_all_runs = 0

    for run_idx, run in enumerate(corpus["runs"]):
        kept_indices = [i for i, cid in enumerate(run.item_ids) if cid in allowed]
        kept_doc_ids = [run.doc_ids[i] for i in kept_indices]
        kept_item_ids = [run.item_ids[i] for i in kept_indices]
        n = len(kept_doc_ids)
        total_docs_all_runs += n

        topic_of: dict[str, str] = {}
        raw_cluster_of: dict[str, int] = {}
        n_clusters = 0

        if n >= max(vc_cfg.k + 2, 30):
            mat = np.stack([vectors[did] for did in kept_doc_ids], axis=0)
            texts = [doc_text[did] for did in kept_doc_ids]
            tokens = [doc_tokens[did] for did in kept_doc_ids]

            features = build_run_features(
                mat, texts, tokens, min_df=vc_cfg.min_df, max_df=vc_cfg.max_df, max_features=vc_cfg.max_features
            )
            adj = build_hybrid_knn_graph(
                features,
                k=vc_cfg.k,
                lexical_weight=vc_cfg.lexical_weight,
                sim_min=vc_cfg.sim_min,
                graph_mode=vc_cfg.graph_mode,
                snn_power=vc_cfg.snn_power,
                block_size=vc_cfg.block_size,
            )
            labels = valley_carve_cluster(adj, features, seed=SEED, config=vc_cfg)
            labels = merge_repeated_story_fragments(labels, features, texts)

            cluster_members: dict[int, list[int]] = defaultdict(list)
            for idx, lbl in enumerate(labels):
                lbl_int = int(lbl)
                if lbl_int >= 0:
                    cluster_members[lbl_int].append(idx)
                    raw_cluster_of[kept_item_ids[idx]] = lbl_int

            n_clusters = len(cluster_members)
            total_clusters_all_runs += n_clusters
            total_outliers_all_runs += n - len(raw_cluster_of)

            cluster_item_sets: dict[int, set[str]] = {}
            centroids: dict[int, np.ndarray] = {}
            cluster_lex: dict[int, dict[str, float]] = {}
            for lbl_int, idxs in cluster_members.items():
                c_items = {kept_item_ids[i] for i in idxs}
                cluster_item_sets[lbl_int] = c_items
                centroids[lbl_int] = normalize(mat[idxs].mean(axis=0))
                cluster_lex[lbl_int] = top_term_weights([tokens[i] for i in idxs])
                kw_count = sum(1 for cid in c_items if not is_seed[cid])
                kw_share = kw_count / len(c_items)
                cluster_kw_shares.append(kw_share)
                if kw_share >= 0.8:
                    keyword_only_clusters_total += 1
                if kw_share >= 0.5:
                    over_50_kw_clusters_total += 1

            matches = match_by_shared_items(
                cluster_item_sets,
                topic_items,
                min_overlap=MATCH_MIN_OVERLAP,
                run_id=run.run_id,
                min_topic_share=MATCH_MIN_TOPIC_SHARE,
                join_min_overlap=JOIN_MIN_OVERLAP,
                join_min_cos=JOIN_MIN_COS,
                join_min_lex_cos=JOIN_MIN_LEX_COS,
                centroids=centroids,
                cluster_lex=cluster_lex,
                recency=topic_recency,
            )
            chosen = {m.label: m.topic_id for m in matches}
            guarded = guard_merged_clusters(
                cluster_item_sets,
                topic_items,
                chosen,
                recency=topic_recency,
                min_items=GUARD_MIN_ITEMS,
                min_share=GUARD_MIN_SHARE,
            )

            next_members: dict[str, set[str]] = defaultdict(set)
            for lbl_int, c_items in cluster_item_sets.items():
                moved = guarded.get(lbl_int, {})
                default_tid = chosen[lbl_int]
                remnant = [cid for cid in c_items if cid not in moved]
                drop_remnant = bool(moved) and len(remnant) < GUARD_DROP_REMNANT_BELOW
                for cid in c_items:
                    if cid in moved:
                        tid = moved[cid]
                        topic_of[cid] = tid
                        next_members[tid].add(cid)
                    elif not drop_remnant:
                        topic_of[cid] = default_tid
                        next_members[default_tid].add(cid)

            recency_key = run.run_id
            for tid, members in next_members.items():
                topic_items[tid] = members
                topic_recency[tid] = recency_key
        else:
            total_outliers_all_runs += n

        present_all = frozenset(kept_item_ids)
        present_seed = frozenset(cid for cid in kept_item_ids if is_seed[cid])
        topic_of_seed = {cid: tid for cid, tid in topic_of.items() if cid in present_seed}

        run_results_all.append(RunResult(run.run_id, run.evaluated_at, present_all, topic_of))
        run_results_seed.append(RunResult(run.run_id, run.evaluated_at, present_seed, topic_of_seed))
        per_run_assignments.append(
            {
                "run_id": run.run_id,
                "evaluated_at": run.evaluated_at.isoformat(),
                "n_docs": n,
                "n_clusters": n_clusters,
                "raw_cluster_of": raw_cluster_of,
                "present_seed": present_seed,
            }
        )

        if (run_idx + 1) % 10 == 0 or run_idx == len(corpus["runs"]) - 1:
            print(
                f"[{spec.name}] run {run_idx + 1}/{len(corpus['runs'])} "
                f"(docs={n}, clusters={n_clusters}, elapsed={time.perf_counter() - t_start:.1f}s)",
                flush=True,
            )

    score_all = score_series(labels_map, run_results_all, None, expectations)
    score_seed = score_series(labels_map, run_results_seed, None, expectations)

    label_richness: dict[str, dict[str, float | int]] = {}
    for lbl, entry in score_all["trends_by_label"].items():
        main_tid = entry["main_topic"]
        if not main_tid:
            label_richness[lbl] = {"runs_active": 0, "mean_topic_size": 0.0, "max_topic_size": 0, "labeled_pairs": entry["pairs"]}
            continue
        sizes = []
        for rr in run_results_all:
            sz = sum(1 for tid in rr.topic_of.values() if tid == main_tid)
            if sz > 0:
                sizes.append(sz)
        label_richness[lbl] = {
            "runs_active": len(sizes),
            "mean_topic_size": round(sum(sizes) / len(sizes), 1) if sizes else 0.0,
            "max_topic_size": max(sizes) if sizes else 0,
            "labeled_pairs": entry["pairs"],
        }

    kw_arr = np.array(cluster_kw_shares, dtype=float) if cluster_kw_shares else np.array([0.0])
    expanded_kept = sum(1 for cid in allowed if not is_seed[cid])
    seed_kept = sum(1 for cid in allowed if is_seed[cid])

    summary = {
        "name": spec.name,
        "ttl_hours": spec.ttl_hours,
        "clustering_method": "valley_carve",
        "elapsed_seconds": round(time.perf_counter() - t_start, 1),
        "corpus": {
            "unique_items_kept": len(allowed),
            "seed_items": seed_kept,
            "expanded_items": expanded_kept,
            "expanded_share_pct": round(100.0 * expanded_kept / max(1, len(allowed)), 1),
            "mean_docs_per_run": round(total_docs_all_runs / len(corpus["runs"]), 1),
            "mean_clusters_per_run": round(total_clusters_all_runs / len(corpus["runs"]), 2),
            "total_unique_topics": len(topic_items),
            "outlier_rate_pct": round(100.0 * total_outliers_all_runs / max(1, total_docs_all_runs), 2),
        },
        "cluster_keyword_share": {
            "total_cluster_instances": total_clusters_all_runs,
            "median": round(float(np.median(kw_arr)), 4),
            "p75": round(float(np.percentile(kw_arr, 75)), 4),
            "p90": round(float(np.percentile(kw_arr, 90)), 4),
            "clusters_ge_50pct_kw": over_50_kw_clusters_total,
            "clusters_ge_50pct_kw_share": round(over_50_kw_clusters_total / max(1, total_clusters_all_runs), 4),
            "clusters_ge_80pct_kw": keyword_only_clusters_total,
            "clusters_ge_80pct_kw_share": round(keyword_only_clusters_total / max(1, total_clusters_all_runs), 4),
        },
        "score_all_kept": {
            "expectations_met": score_all["expectations_met"],
            "partition": score_all["partition"],
            "trends_by_label": {
                k: {
                    "pairs": v["pairs"],
                    "coverage": v["coverage"],
                    "purity": v["purity"],
                    "fragments": v["fragments"],
                    "clustered_share": v["clustered_share"],
                    "met": v["met"],
                    "checked": v["checked"],
                    "all_met": v["all_met"],
                }
                for k, v in score_all["trends_by_label"].items()
            },
        },
        "score_seed_subset": {
            "expectations_met": score_seed["expectations_met"],
            "partition": score_seed["partition"],
            "trends_by_label": {
                k: {
                    "pairs": v["pairs"],
                    "coverage": v["coverage"],
                    "purity": v["purity"],
                    "fragments": v["fragments"],
                    "met": v["met"],
                    "checked": v["checked"],
                    "all_met": v["all_met"],
                }
                for k, v in score_seed["trends_by_label"].items()
            },
        },
        "richness": {
            "mean_topic_size_across_14_labels": round(
                sum(v["mean_topic_size"] for v in label_richness.values()) / max(1, len(label_richness)),
                1,
            ),
            "mean_labeled_pairs_per_label": round(
                sum(v["labeled_pairs"] for v in label_richness.values()) / max(1, len(label_richness)),
                1,
            ),
            "by_label": label_richness,
        },
    }
    return spec.name, summary, per_run_assignments


def compare_seed_vs_candidate(
    seed_runs: list[dict[str, Any]],
    cand_runs: list[dict[str, Any]],
    is_seed: dict[str, bool],
    ari_fn: Any,
) -> dict[str, Any]:
    """Measure discovery impact: natural clusters preserved, swallowed or dissolved, and cross-ARI on seed docs."""

    ari_values: list[float] = []
    total_seed_clusters = 0
    preserved_total = 0
    swallowed_merged_total = 0
    swallowed_diluted_total = 0
    dissolved_total = 0
    kw_only_cand_clusters = 0
    total_cand_clusters = 0

    for sr, cr in zip(seed_runs, cand_runs, strict=True):
        seed_items = sorted(sr["present_seed"])
        if not seed_items:
            continue
        s_map = sr["raw_cluster_of"]
        c_map = cr["raw_cluster_of"]

        s_labels = [str(s_map.get(cid, -1)) for cid in seed_items]
        c_labels = [str(c_map.get(cid, -1)) for cid in seed_items]
        if len(set(s_labels)) > 1 and len(set(c_labels)) > 1:
            ari_values.append(float(ari_fn(s_labels, c_labels)))

        s_clusters: dict[int, set[str]] = defaultdict(set)
        for cid, cl in s_map.items():
            s_clusters[cl].add(cid)

        c_clusters_all: dict[int, set[str]] = defaultdict(set)
        for cid, cl in c_map.items():
            c_clusters_all[cl].add(cid)

        total_cand_clusters += len(c_clusters_all)
        for members in c_clusters_all.values():
            kw_cnt = sum(1 for cid in members if not is_seed[cid])
            if kw_cnt / len(members) >= 0.8:
                kw_only_cand_clusters += 1

        dominant_target: dict[int, tuple[int | None, float]] = {}
        target_owners: dict[int, list[int]] = defaultdict(list)
        for s_cl, members in s_clusters.items():
            total_seed_clusters += 1
            dest = Counter(c_map.get(cid, -1) for cid in members)
            outlier_share = dest.get(-1, 0) / len(members)
            if outlier_share >= 0.5:
                dissolved_total += 1
                dominant_target[s_cl] = (None, outlier_share)
                continue
            non_out = [(cnt, cl) for cl, cnt in dest.items() if cl != -1]
            best_cnt, best_cl = max(non_out)
            dominant_target[s_cl] = (best_cl, best_cnt / len(members))
            target_owners[best_cl].append(s_cl)

        for s_cl, members in s_clusters.items():
            best_cl, _share = dominant_target[s_cl]
            if best_cl is None:
                continue
            if len(target_owners[best_cl]) >= 2:
                swallowed_merged_total += 1
            elif len(c_clusters_all[best_cl]) >= 2 * len(members):
                swallowed_diluted_total += 1
            else:
                preserved_total += 1

    return {
        "mean_ari_on_seed_docs": round(sum(ari_values) / max(1, len(ari_values)), 4),
        "seed_cluster_instances": total_seed_clusters,
        "preserved": preserved_total,
        "preserved_pct": round(100.0 * preserved_total / max(1, total_seed_clusters), 1),
        "swallowed_merged_with_other_seed": swallowed_merged_total,
        "swallowed_diluted_2x": swallowed_diluted_total,
        "swallowed_total": swallowed_merged_total + swallowed_diluted_total,
        "swallowed_pct": round(100.0 * (swallowed_merged_total + swallowed_diluted_total) / max(1, total_seed_clusters), 1),
        "dissolved_to_outlier": dissolved_total,
        "dissolved_pct": round(100.0 * dissolved_total / max(1, total_seed_clusters), 1),
        "candidate_cluster_instances": total_cand_clusters,
        "candidate_keyword_only_clusters": kw_only_cand_clusters,
        "candidate_keyword_only_pct": round(100.0 * kw_only_cand_clusters / max(1, total_cand_clusters), 1),
    }


def analyze_organic_renewal_threshold(corpus: dict[str, Any], labels_map: dict[str, Any]) -> dict[str, Any]:
    """Measure organic (seed) item counts in 7-day windows for all 14 labels to validate `renewal_min_natural_items`."""

    is_seed: dict[str, bool] = corpus["is_seed"]
    per_label_runs: dict[str, list[int]] = defaultdict(list)

    for run in corpus["runs"]:
        lbl_seed = Counter()
        lbl_any = Counter()
        for cid in run.item_ids:
            row = labels_map.get(cid)
            if row is None or row.unsure or row.label == "noise":
                continue
            lbl_any[row.label] += 1
            if is_seed[cid]:
                lbl_seed[row.label] += 1
        for lbl, total_cnt in lbl_any.items():
            if total_cnt >= 10:
                per_label_runs[lbl].append(lbl_seed[lbl])

    summary: dict[str, Any] = {}
    for lbl in sorted(per_label_runs):
        vals = per_label_runs[lbl]
        arr = np.array(vals, dtype=int)
        summary[lbl] = {
            "active_runs": len(vals),
            "min_seed": int(arr.min()),
            "median_seed": float(np.median(arr)),
            "max_seed": int(arr.max()),
            "share_ge_3": round(float((arr >= 3).mean()), 3),
            "share_ge_5": round(float((arr >= 5).mean()), 3),
            "share_ge_10": round(float((arr >= 10).mean()), 3),
        }
    return summary


def main() -> None:
    """Execute Lab 3.15 in parallel on valley_carve and write full metrics to the output JSON file."""

    global _SHARED_CORPUS, _SHARED_GT_SCRIPTS, _SHARED_LABELS, _SHARED_EXPECTATIONS
    args = parse_args()
    t0 = time.perf_counter()

    _SHARED_GT_SCRIPTS = str(args.gt_scripts)
    sys.path.insert(0, _SHARED_GT_SCRIPTS)
    from scoring import adjusted_rand_index
    from trend_scoring import load_expectations, parse_labels

    raw_labels = [
        json.loads(line)
        for line in (args.labels_dir / "labels.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    _SHARED_LABELS = parse_labels(raw_labels)
    _SHARED_EXPECTATIONS = load_expectations(args.labels_dir / "expectations.json")

    print(f"Loading corpus from MongoDB (series={args.series})...", flush=True)
    _SHARED_CORPUS = load_corpus_from_mongo(args.series)
    print(
        f"Loaded {len(_SHARED_CORPUS['runs'])} runs, {len(_SHARED_CORPUS['is_seed'])} unique kept items "
        f"(seed={sum(_SHARED_CORPUS['is_seed'].values())}, expanded_only={sum(not v for v in _SHARED_CORPUS['is_seed'].values())}). "
        f"Running {len(SCENARIOS)} valley_carve scenarios with {args.workers} workers...",
        flush=True,
    )

    label_breakdown: dict[str, dict[str, int | float]] = {}
    lbl_cnts: dict[str, Counter] = defaultdict(Counter)
    for cid, seed in _SHARED_CORPUS["is_seed"].items():
        row = _SHARED_LABELS.get(cid)
        if row is not None and not row.unsure and row.label != "noise":
            lbl_cnts[row.label]["seed" if seed else "expanded"] += 1
    for lbl in sorted(lbl_cnts):
        se, ex = lbl_cnts[lbl]["seed"], lbl_cnts[lbl]["expanded"]
        tot = se + ex
        label_breakdown[lbl] = {"seed": se, "expanded": ex, "total": tot, "expanded_pct": round(100.0 * ex / max(1, tot), 1)}

    scenario_summaries: dict[str, Any] = {}
    scenario_runs: dict[str, list[dict[str, Any]]] = {}

    ctx = mp.get_context("fork")
    with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(SCENARIOS))), mp_context=ctx) as pool:
        futures = {pool.submit(run_scenario, spec): spec for spec in SCENARIOS}
        for future in as_completed(futures):
            name, summary, per_run = future.result()
            scenario_summaries[name] = summary
            scenario_runs[name] = per_run
            print(
                f"Finished {name}: exp_met(all)={summary['score_all_kept']['expectations_met']['percent']}% "
                f"ARI(all)={summary['score_all_kept']['partition']['ari']} "
                f"exp_met(seed)={summary['score_seed_subset']['expectations_met']['percent']}% "
                f"ARI(seed)={summary['score_seed_subset']['partition']['ari']} "
                f"in {summary['elapsed_seconds']}s",
                flush=True,
            )

    ordered = [s.name for s in SCENARIOS]
    scenario_summaries = {k: scenario_summaries[k] for k in ordered}

    comparisons = {
        f"{name}_vs_seed_only": compare_seed_vs_candidate(
            scenario_runs["seed_only"], scenario_runs[name], _SHARED_CORPUS["is_seed"], adjusted_rand_index
        )
        for name in ("ttl_24h", "ttl_72h", "ttl_7d", "full")
    }

    organic_renewal = analyze_organic_renewal_threshold(_SHARED_CORPUS, _SHARED_LABELS)

    output = {
        "series": args.series,
        "clustering_method": "valley_carve + subtrend_dedup + SmartMatch",
        "runs": len(_SHARED_CORPUS["runs"]),
        "total_wall_seconds": round(time.perf_counter() - t0, 1),
        "window_start": _SHARED_CORPUS["runs"][0].evaluated_at.isoformat(),
        "window_end": _SHARED_CORPUS["runs"][-1].evaluated_at.isoformat(),
        "ttl_t0_rule": f"first timestamp in backtest window with >= {TTL_BURST_MIN_POSTS} posts within {TTL_BURST_WINDOW_HOURS}h",
        "label_breakdown": label_breakdown,
        "scenarios": scenario_summaries,
        "comparisons_vs_seed_only": comparisons,
        "organic_renewal_analysis": organic_renewal,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote results to {args.output} in {output['total_wall_seconds']}s", flush=True)


if __name__ == "__main__":
    main()
