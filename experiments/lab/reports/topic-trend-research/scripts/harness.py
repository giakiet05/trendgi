"""Exact-parity offline 59-run pipeline simulator and Goal evaluator on the flat-volume corpus.

Replays CLUSTER -> MATCH -> EVALUATE_TRENDS using the exact functions from `trend_processor.processing`
and scores every series with `trend_scoring.score_series` (55 criteria) plus Goal-specific diagnostics
(7 small/medium labels purity, 7 large labels non-regression, ECCO true delay & per-run trace,
Learjet duplicate/orphan tracking, orphan trend-runs, active topics/run LLM cost proxy, and runtime/RAM).
"""

from __future__ import annotations

import json
import re
import resource
import statistics
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from trend_processor.lab import apply_overrides
from trend_processor.processing.clustering import normalize
from trend_processor.processing.detection import TRUE, detect_windows, window_totals
from trend_processor.processing.lifecycle import (
    OPEN_TREND_STATUSES,
    LifecycleState,
    next_trend_state,
    open_trend,
)
from trend_processor.processing.matching import (
    guard_merged_clusters,
    match_by_shared_items,
)
from trend_processor.processing.signals import Member, lifecycle_shares
from trend_processor.processing.topic_status import ARCHIVED, topic_status
from trend_processor.steps.evaluate_trends import observation_id
from trend_processor.worker.schemas import DetectionParameters, ProcessingParameters

if "/gt" not in sys.path:
    sys.path.insert(0, "/gt")
from trend_scoring import (  # noqa: E402
    RunResult,
    StoredTrend,
    load_expectations,
    parse_labels,
    score_series,
)

SMALL_LABELS = (
    "ecco",
    "laos_na_visit",
    "a2_prison_escape",
    "binance_hack",
    "shark_binh_trial",
    "us_midterms",
    "quan_nha_haha",
)
LARGE_LABELS = (
    "bigbang",
    "organ_donation",
    "olympia",
    "iphone_duo",
    "halloween",
    "france_unrest",
    "california_fitness",
)
ECCO_FIRST_POST_UTC = datetime(2026, 11, 2, 12, 44, 0, tzinfo=timezone.utc)
ECCO_WATCH_STAMPS = (
    "2026-11-03T05:00",
    "2026-11-03T11:00",
    "2026-11-03T17:00",
    "2026-11-03T23:00",
    "2026-11-04T05:00",
)
LEARJET_RE = re.compile(r"\blearjet\b", re.IGNORECASE)


@dataclass(frozen=True)
class DocRecord:
    """One exported document in the flat-volume corpus."""

    index: int
    document_id: str
    content_item_id: str
    source: str
    published_at: datetime
    channel: str | None
    is_seed: bool
    interactions: float | None
    analysis_text: str
    keyword_tokens: str | None


@dataclass(frozen=True)
class RunSpec:
    """Metadata and document indices for one evaluation run."""

    index: int
    run_id: str
    evaluated_at: datetime
    present_indices: tuple[int, ...]
    kept_indices: tuple[int, ...]


@dataclass
class FlatCorpus:
    """In-memory flat-volume 59-run corpus, embeddings, and cached UMAP projections."""

    docs: list[DocRecord]
    embeddings: np.ndarray
    runs: list[RunSpec]
    base_parameters: dict
    collection_start: datetime
    umap_by_seed: dict[int, list[np.ndarray]]
    learjet_items: frozenset[str] = field(default_factory=frozenset)

    def kept_members(self, doc_indices: Sequence[int]) -> list[Member]:
        """Convert document indices into `signals.Member` objects for trend detection.

        Args:
            doc_indices: Corpus document indices.

        Returns:
            List of `Member` records.
        """

        return [
            Member(
                published_at=self.docs[i].published_at,
                source=self.docs[i].source,
                channel=self.docs[i].channel,
                interactions=self.docs[i].interactions,
                document_id=self.docs[i].document_id,
            )
            for i in doc_indices
        ]


def load_corpus(cache_dir: Path) -> FlatCorpus:
    """Load the exported flat-volume corpus and cached UMAP reductions from disk.

    Args:
        cache_dir: Directory written by `export_flat_corpus.py`.

    Returns:
        Populated `FlatCorpus`.
    """

    meta = json.loads((cache_dir / "runs.json").read_text(encoding="utf-8"))
    embeddings = np.load(cache_dir / "embeddings.npy").astype(np.float32)
    docs: list[DocRecord] = []
    learjet_items: set[str] = set()
    with (cache_dir / "docs.jsonl").open(encoding="utf-8") as handle:
        for idx, line in enumerate(handle):
            row = json.loads(line)
            text = row.get("analysis_text") or ""
            if LEARJET_RE.search(text):
                learjet_items.add(row["content_item_id"])
            docs.append(DocRecord(
                index=idx,
                document_id=row["document_id"],
                content_item_id=row["content_item_id"],
                source=row["source"],
                published_at=datetime.fromisoformat(row["published_at"]),
                channel=row.get("channel"),
                is_seed=bool(row.get("is_seed", False)),
                interactions=row.get("interactions"),
                analysis_text=text,
                keyword_tokens=row.get("keyword_tokens"),
            ))
    runs = [
        RunSpec(
            index=i,
            run_id=row["run_id"],
            evaluated_at=datetime.fromisoformat(row["evaluated_at"]),
            present_indices=tuple(row["present_indices"]),
            kept_indices=tuple(row["kept_indices"]),
        )
        for i, row in enumerate(meta["runs"])
    ]
    umap_by_seed: dict[int, list[np.ndarray]] = {}
    for seed in (42, 43, 44):
        path = cache_dir / f"umap_s{seed}.npz"
        if path.exists():
            data = np.load(path)
            umap_by_seed[seed] = [data[f"run_{i:02d}"].astype(np.float32) for i in range(len(runs))]
    col_start = datetime.fromisoformat(meta["collection_start"])
    base_params = dict(meta["base_parameters"])
    if isinstance(base_params.get("coverage_start"), str):
        dt = datetime.fromisoformat(base_params["coverage_start"])
        base_params["coverage_start"] = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()
    return FlatCorpus(
        docs=docs,
        embeddings=embeddings,
        runs=runs,
        base_parameters=base_params,
        collection_start=col_start,
        umap_by_seed=umap_by_seed,
        learjet_items=frozenset(learjet_items),
    )


def renumber_by_size(labels: np.ndarray) -> np.ndarray:
    """Renumber non-negative cluster labels by descending cluster size (matching BERTopic `describe`).

    Args:
        labels: Raw integer cluster labels (`-1` for outliers).

    Returns:
        Renumbered labels (`0` = largest cluster, `-1` = outlier).
    """

    labels = np.asarray(labels, dtype=int)
    counts = Counter(int(x) for x in labels if x >= 0)
    if not counts:
        return labels.copy()
    ordered = sorted(counts, key=lambda lbl: (-counts[lbl], lbl))
    remap = {old: new for new, old in enumerate(ordered)}
    return np.array([remap[int(x)] if x >= 0 else -1 for x in labels], dtype=int)


@dataclass
class _TopicRecord:
    """Mutable topic state during a simulated 59-run series."""

    items: frozenset[str]
    last_seen_at: datetime
    last_run_idx: int
    centroid: np.ndarray


@dataclass
class _TrendRecord:
    """Mutable trend state during a simulated 59-run series."""

    trend_id: str
    topic_id: str
    created_at: datetime
    created_by_run_id: str
    lifecycle: LifecycleState


@dataclass(frozen=True)
class MatchConfig:
    """Configuration for standard pipeline matching and merge guard."""

    min_overlap: float = 0.2
    join_min_overlap: float | None = 0.5
    join_min_cos: float | None = 0.4
    guard_min_items: int = 30
    guard_min_share: float = 0.3
    guard_trend_min_items: int = 0
    max_item_age_hours: int = 720


@dataclass(frozen=True)
class SeriesOutput:
    """Full assignment and trend outputs for one 59-run seed simulation."""

    seed: int
    run_results: list[RunResult]
    stored_trends: list[StoredTrend]
    open_trends_by_run: list[dict[str, str]]
    active_units_per_run: list[int]
    total_units_created: int
    cluster_sizes_ecco_watch: dict[str, list[str]]
    runtime_seconds: float
    peak_rss_mb: float


def simulate_trend_step(
    *,
    run: RunSpec,
    corpus: FlatCorpus,
    topic_of_doc: Mapping[int, str],
    topic_last_seen: Mapping[str, datetime],
    open_trends: dict[str, _TrendRecord],
    ended_trends: dict[str, _TrendRecord],
    all_stored: list[StoredTrend],
    params: ProcessingParameters,
    det_params: DetectionParameters,
    namespace: str,
) -> dict[str, str]:
    """Execute one run of `EvaluateTrendsStep` (no-LLM mode, lifecycle v2) in memory.

    Args:
        run: Current run specification.
        corpus: Loaded flat-volume corpus.
        topic_of_doc: Mapping from corpus doc index to assigned topic/unit ID in this run.
        topic_last_seen: Latest `evaluated_at` when each topic had members (including this run).
        open_trends: Mutable map of currently open trends keyed by topic ID.
        ended_trends: Mutable map of most recently ended trends keyed by topic ID.
        all_stored: Mutable list accumulating every opened `StoredTrend`.
        params: Run processing parameters.
        det_params: Trend detection parameters (matching `lab evaluate` defaults).
        namespace: Series namespace used for deterministic trend IDs.

    Returns:
        Snapshot `{trend_id: topic_id}` of trends that are open after this run.
    """

    evaluated_at = run.evaluated_at
    published = [corpus.docs[i].published_at for i in run.present_indices]
    window_hours_list = det_params.windows_hours or (params.trend_window_hours,)
    totals = {h: window_totals(published, evaluated_at, h, det_params.baseline_days) for h in window_hours_list}

    members_by_topic: dict[str, list[Member]] = defaultdict(list)
    for doc_idx, topic_id in topic_of_doc.items():
        d = corpus.docs[doc_idx]
        members_by_topic[topic_id].append(Member(d.published_at, d.source, d.channel, d.interactions, d.document_id))

    topic_ids = sorted(set(members_by_topic) | set(open_trends))
    next_open: dict[str, _TrendRecord] = {}
    for topic_id in topic_ids:
        t_members = members_by_topic.get(topic_id, [])
        detection = detect_windows(
            t_members,
            evaluated_at=evaluated_at,
            trend_window_hours=params.trend_window_hours,
            params=det_params,
            totals=totals,
            flagged=None,
            scope=None,
        )
        opens = detection.decision == TRUE
        state = open_trends.get(topic_id)
        member_times = [m.published_at for m in t_members]
        share, pre_trend = lifecycle_shares(member_times, published, evaluated_at)
        ended = ended_trends.get(topic_id) if state is None and topic_id in members_by_topic else None
        previous = state or ended
        lifecycle: LifecycleState | None = None
        if previous is not None:
            lifecycle, _reasons = next_trend_state(previous.lifecycle, share, evaluated_at, params.lifecycle, opens=opens)
            state = previous
            if ended is not None and lifecycle.status == "ENDED":
                ended_trends[topic_id] = replace(ended, lifecycle=lifecycle)
                lifecycle = None
        elif opens:
            lifecycle = open_trend(evaluated_at, share, pre_trend)
        status = lifecycle.status if lifecycle is not None else None

        last_seen = topic_last_seen.get(topic_id)
        if state is not None and status in OPEN_TREND_STATUSES and last_seen is not None:
            if topic_status(last_seen, evaluated_at) == ARCHIVED:
                status = "ENDED"
                if lifecycle is not None:
                    lifecycle = replace(lifecycle, status="ENDED", ended_at=evaluated_at, dip_share=None)

        if status is not None and lifecycle is not None:
            created = state is None
            if created:
                trend_id = observation_id(run.run_id, f"trend:{namespace}:{topic_id}")
                rec = _TrendRecord(trend_id, topic_id, evaluated_at, run.run_id, lifecycle)
                all_stored.append(StoredTrend(trend_id, topic_id, evaluated_at, run.run_id, None))
            else:
                rec = replace(state, lifecycle=lifecycle)
            if status in OPEN_TREND_STATUSES:
                next_open[topic_id] = rec
            elif status == "ENDED":
                ended_trends[topic_id] = rec

    open_trends.clear()
    open_trends.update(next_open)
    return {rec.trend_id: topic_id for topic_id, rec in open_trends.items()}


def run_standard_series(
    corpus: FlatCorpus,
    *,
    seed: int,
    cluster_fn: Callable[[FlatCorpus, RunSpec, int], np.ndarray],
    match_cfg: MatchConfig = MatchConfig(),
    det_params: DetectionParameters | None = None,
    namespace: str = "sim",
    ecco_items: frozenset[str] = frozenset(),
) -> SeriesOutput:
    """Run a full 59-run series with custom clustering and standard pipeline matching + detection.

    Args:
        corpus: Exported flat-volume corpus.
        seed: Random seed (`42`, `43`, or `44`).
        cluster_fn: Function `(corpus, run, seed) -> labels` aligned with `run.kept_indices` (`-1` = outlier).
        match_cfg: Matching and merge-guard parameters.
        det_params: Optional detection parameter overrides (defaults to `DetectionParameters()`).
        namespace: Trend namespace string.
        ecco_items: Optional set of ECCO item IDs solely for post-hoc cluster trace logging.

    Returns:
        `SeriesOutput` ready for `score_goal`.
    """

    t0 = time.perf_counter()
    params = apply_overrides(corpus.base_parameters, {"seed": seed, "topic_namespace": namespace})
    det = det_params or DetectionParameters()

    topics: dict[str, _TopicRecord] = {}
    open_trends: dict[str, _TrendRecord] = {}
    ended_trends: dict[str, _TrendRecord] = {}
    all_stored: list[StoredTrend] = []
    run_results: list[RunResult] = []
    open_trends_by_run: list[dict[str, str]] = []
    active_units_per_run: list[int] = []
    ecco_watch: dict[str, list[str]] = {}

    for run in corpus.runs:
        raw_labels = cluster_fn(corpus, run, seed)
        labels = renumber_by_size(raw_labels)
        kept = run.kept_indices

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

        since = run.evaluated_at - timedelta(hours=match_cfg.max_item_age_hours)
        live = [tid for tid, rec in topics.items() if rec.last_seen_at >= since]
        topic_items = {tid: topics[tid].items for tid in live}
        recency = {tid: f"{topics[tid].last_run_idx:04d}" for tid in live}

        matches = match_by_shared_items(
            cluster_items,
            topic_items,
            min_overlap=match_cfg.min_overlap,
            run_id=run.run_id,
            join_min_overlap=match_cfg.join_min_overlap,
            join_min_cos=match_cfg.join_min_cos,
            centroids=centroids,
            recency=recency,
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
            for doc_idx in idxs:
                item_id = corpus.docs[doc_idx].content_item_id
                tid = moved.get(item_id, default_tid)
                topic_of_doc[doc_idx] = tid
                topic_of_item[item_id] = tid
                members_items[tid].add(item_id)
                members_indices[tid].append(doc_idx)

        for tid, item_set in members_items.items():
            cent = normalize(corpus.embeddings[members_indices[tid]].mean(axis=0))
            topics[tid] = _TopicRecord(frozenset(item_set), run.evaluated_at, run.index, cent)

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


def score_goal(
    output: SeriesOutput,
    corpus: FlatCorpus,
    labels: Mapping,
    expectations: Mapping,
) -> dict:
    """Compute the official 55-check trend report plus all Goal-specific diagnostics.

    Args:
        output: One seed's `SeriesOutput`.
        corpus: Loaded flat-volume corpus.
        labels: Parsed trend labels (`trend_scoring.parse_labels`).
        expectations: Parsed `expectations.json`.

    Returns:
        Dictionary containing the full `score_series` metrics and Goal diagnostics.
    """

    report = score_series(labels, output.run_results, output.stored_trends, expectations)
    by_label = report["trends_by_label"]

    small_pur_met = [
        name for name in SMALL_LABELS
        if any(c["check"] == "purity" and c["met"] is True for c in by_label[name]["checks"])
    ]
    large_summary = {
        name: {
            "cov": by_label[name]["coverage"],
            "pur": by_label[name]["purity"],
            "frag": by_label[name]["fragments"],
            "all_met": by_label[name]["all_met"],
            "missed": [c["check"] for c in by_label[name]["checks"] if c["met"] is False],
        }
        for name in LARGE_LABELS
    }
    small_summary = {
        name: {
            "cov": by_label[name]["coverage"],
            "pur": by_label[name]["purity"],
            "frag": by_label[name]["fragments"],
            "delay": by_label[name]["detection"]["delay_hours"],
            "opened_at": by_label[name]["detection"]["opened_at"],
            "all_met": by_label[name]["all_met"],
            "missed": [c["check"] for c in by_label[name]["checks"] if c["met"] is False],
        }
        for name in SMALL_LABELS
    }

    ecco_det = by_label["ecco"]["detection"]
    ecco_true_delay = None
    if ecco_det["detected"] and ecco_det["opened_at"]:
        opened = datetime.fromisoformat(ecco_det["opened_at"].replace("Z", "+00:00"))
        ecco_true_delay = round((opened - ECCO_FIRST_POST_UTC).total_seconds() / 3600, 2)

    ecco_items = {iid for iid, row in labels.items() if row.label == "ecco" and not row.unsure}
    ecco_topic_trace: dict[str, list[str]] = {}
    for run in output.run_results:
        stamp = run.evaluated_at.strftime("%Y-%m-%dT%H:%M")
        if stamp in ECCO_WATCH_STAMPS:
            sizes = Counter(run.topic_of.values())
            hits = Counter(run.topic_of[iid] for iid in ecco_items if iid in run.topic_of)
            ecco_topic_trace[stamp] = [f"{tid[:8]}:{cnt}/{sizes[tid]}" for tid, cnt in hits.most_common(2)]

    # Orphaned open-trend runs and Learjet diagnostics (strictly post-hoc evaluation).
    orphan_runs = 0
    total_open_runs = 0
    learjet_trends: list[dict] = []
    by_run = {r.run_id: r for r in output.run_results}
    for tr in output.stored_trends:
        r = by_run.get(tr.created_by_run_id or "")
        if r is None:
            continue
        t_items = [iid for iid, tid in r.topic_of.items() if tid == tr.topic_id]
        lj_cnt = sum(1 for iid in t_items if iid in corpus.learjet_items)
        lj_in_run = sum(1 for iid in r.present if iid in corpus.learjet_items)
        if lj_cnt >= 3 and (lj_cnt / max(len(t_items), 1) >= 0.2 or lj_cnt / max(lj_in_run, 1) >= 0.5):
            learjet_trends.append({
                "trend_id": tr.trend_id[:8],
                "topic_id": tr.topic_id[:8],
                "opened_at": tr.created_at.strftime("%Y-%m-%dT%H:%M"),
                "lj_cnt": lj_cnt,
                "topic_size": len(t_items),
            })

    lj_trend_ids = {t["trend_id"] for t in learjet_trends}
    lj_orphan_runs = 0
    for run_res, open_snap in zip(output.run_results, output.open_trends_by_run, strict=True):
        present_topics = set(run_res.topic_of.values())
        lj_present_in_run = any(iid in corpus.learjet_items for iid in run_res.present)
        for tid_full, topic_id in open_snap.items():
            total_open_runs += 1
            if topic_id not in present_topics:
                orphan_runs += 1
                if tid_full[:8] in lj_trend_ids and lj_present_in_run:
                    lj_orphan_runs += 1

    # Learjet pooled coverage/purity across runs where Learjet exists.
    lj_pair_topics = Counter()
    lj_total_pairs = 0
    topic_total_pairs = Counter()
    for run_res in output.run_results:
        for iid in run_res.present:
            tid = run_res.topic_of.get(iid)
            if tid is not None:
                topic_total_pairs[tid] += 1
            if iid in corpus.learjet_items:
                lj_total_pairs += 1
                if tid is not None:
                    lj_pair_topics[tid] += 1
    lj_main_tid, lj_main_cnt = lj_pair_topics.most_common(1)[0] if lj_pair_topics else (None, 0)
    lj_cov = round(lj_main_cnt / lj_total_pairs, 3) if lj_total_pairs else 0.0
    lj_pur = round(lj_main_cnt / topic_total_pairs[lj_main_tid], 3) if lj_main_tid else 0.0

    return {
        "seed": output.seed,
        "expectations_met": report["expectations_met"],
        "false_positives": report["false_positives"],
        "partition": report["partition"],
        "small_purity_met_count": len(small_pur_met),
        "small_purity_met": small_pur_met,
        "small_labels": small_summary,
        "large_labels": large_summary,
        "ecco_true_delay_hours": ecco_true_delay,
        "ecco_topic_trace": ecco_topic_trace,
        "ecco_cluster_trace": output.cluster_sizes_ecco_watch,
        "learjet": {
            "trends_opened": len(learjet_trends),
            "trends": learjet_trends,
            "orphan_runs": lj_orphan_runs,
            "coverage": lj_cov,
            "purity": lj_pur,
        },
        "orphan_trend_runs": orphan_runs,
        "total_open_trend_runs": total_open_runs,
        "topics_per_run_mean": round(statistics.mean(output.active_units_per_run), 1),
        "topics_per_run_last20": round(statistics.mean(output.active_units_per_run[-20:]), 1),
        "total_topics_created": output.total_units_created,
        "runtime_seconds": output.runtime_seconds,
        "peak_rss_mb": output.peak_rss_mb,
        "stored_trends": report["stored_trends"],
        "full_report": report,
    }


def summarize_three_seeds(name: str, seed_scores: Sequence[dict]) -> dict:
    """Aggregate 3-seed Goal scores into a single comparison summary.

    Args:
        name: Experiment name.
        seed_scores: List of `score_goal` dicts for seeds 42, 43, 44.

    Returns:
        Aggregated dictionary with means, ranges, and per-seed breakdowns.
    """

    pcts = [s["expectations_met"]["percent"] for s in seed_scores]
    all_mets = [s["expectations_met"]["labels_all_met"] for s in seed_scores]
    aris = [s["partition"]["ari"] for s in seed_scores]
    fps = [s["false_positives"]["count"] for s in seed_scores]
    small_purs = [s["small_purity_met_count"] for s in seed_scores]
    ecco_purs = [s["small_labels"]["ecco"]["pur"] or 0.0 for s in seed_scores]
    ecco_covs = [s["small_labels"]["ecco"]["cov"] or 0.0 for s in seed_scores]
    ecco_delays = [s["ecco_true_delay_hours"] for s in seed_scores]
    topics_last20 = [s["topics_per_run_last20"] for s in seed_scores]
    orphans = [s["orphan_trend_runs"] for s in seed_scores]
    lj_cnts = [s["learjet"]["trends_opened"] for s in seed_scores]
    lj_purs = [s["learjet"]["purity"] for s in seed_scores]
    runtimes = [s["runtime_seconds"] for s in seed_scores]
    rss = max(s["peak_rss_mb"] for s in seed_scores)

    return {
        "name": name,
        "percent_mean": round(statistics.mean(pcts), 2),
        "percent_by_seed": pcts,
        "all_met_mean": round(statistics.mean(all_mets), 2),
        "all_met_by_seed": all_mets,
        "ari_mean": round(statistics.mean(aris), 4),
        "ari_by_seed": aris,
        "fp_mean": round(statistics.mean(fps), 2),
        "fp_by_seed": fps,
        "small_purity_mean": round(statistics.mean(small_purs), 2),
        "small_purity_by_seed": small_purs,
        "ecco_cov_by_seed": [round(x, 3) for x in ecco_covs],
        "ecco_pur_by_seed": [round(x, 3) for x in ecco_purs],
        "ecco_true_delay_by_seed": ecco_delays,
        "learjet_trends_by_seed": lj_cnts,
        "learjet_pur_by_seed": lj_purs,
        "orphan_runs_by_seed": orphans,
        "topics_last20_mean": round(statistics.mean(topics_last20), 1),
        "runtime_mean_s": round(statistics.mean(runtimes), 2),
        "peak_rss_mb": rss,
        "per_seed": [{k: v for k, v in s.items() if k != "full_report"} for s in seed_scores],
    }


def format_summary_line(agg: dict) -> str:
    """Format one aggregated 3-seed summary as a compact readable string."""

    return (
        f"{agg['name']:<28} pct={agg['percent_mean']:5.2f}% {agg['percent_by_seed']} | "
        f"all={agg['all_met_mean']:4.2f} {agg['all_met_by_seed']} | "
        f"ARI={agg['ari_mean']:.3f} | FP={agg['fp_mean']:4.2f} {agg['fp_by_seed']} | "
        f"smPur={agg['small_purity_mean']:.1f}/7 {agg['small_purity_by_seed']} | "
        f"ECCO pur={agg['ecco_pur_by_seed']} d={agg['ecco_true_delay_by_seed']} | "
        f"LJ={agg['learjet_trends_by_seed']} pur={agg['learjet_pur_by_seed']} | "
        f"top20={agg['topics_last20_mean']:4.1f} | orph={agg['orphan_runs_by_seed']} | "
        f"{agg['runtime_mean_s']}s {agg['peak_rss_mb']}MB"
    )
