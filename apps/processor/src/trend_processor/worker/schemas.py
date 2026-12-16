"""Closed request and response schemas of the private job API."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from trend_contracts import Source
from trend_contracts.compose_recipes import load_recipes
from trend_contracts.embedding_profiles import load_profiles


class JobStep(StrEnum):
    """Pipeline steps this worker can execute."""

    SEAL_INPUT = "SEAL_INPUT"
    STORE_OBSERVATIONS = "STORE_OBSERVATIONS"
    EXTRACT_OCR = "EXTRACT_OCR"
    BUILD_DOCUMENTS = "BUILD_DOCUMENTS"
    SELECT_DOCUMENTS = "SELECT_DOCUMENTS"
    EMBED_DOCUMENTS = "EMBED_DOCUMENTS"
    FILTER_OFF_QUERY = "FILTER_OFF_QUERY"
    CLUSTER_DOCUMENTS = "CLUSTER_DOCUMENTS"
    MATCH_TOPICS = "MATCH_TOPICS"
    ANALYZE_TOPICS = "ANALYZE_TOPICS"
    EVALUATE_TRENDS = "EVALUATE_TRENDS"
    ANALYZE_TRENDS = "ANALYZE_TRENDS"


PROCESSING_STEPS = frozenset({JobStep.SELECT_DOCUMENTS, JobStep.EMBED_DOCUMENTS, JobStep.FILTER_OFF_QUERY,
                              JobStep.CLUSTER_DOCUMENTS, JobStep.MATCH_TOPICS, JobStep.ANALYZE_TOPICS,
                              JobStep.EVALUATE_TRENDS, JobStep.ANALYZE_TRENDS})


class JobKind(StrEnum):
    """Kind of pipeline run the job belongs to."""

    INGEST = "INGEST"
    REPROCESS = "REPROCESS"
    EVALUATE = "EVALUATE"


class JobState(StrEnum):
    """Execution state of one accepted job."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    CANCEL_REQUESTED = "CANCEL_REQUESTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


ACTIVE_STATES = frozenset({JobState.QUEUED, JobState.RUNNING, JobState.CANCEL_REQUESTED})


class Closed(BaseModel):
    """Reject unknown fields so contract drift fails loudly."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class OffsetRangeModel(Closed):
    """Half-open Kafka range `[start_offset, end_offset)`."""

    topic: str = Field(min_length=1)
    partition: int = Field(ge=0, strict=True)
    start_offset: int = Field(ge=0, strict=True)
    end_offset: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def _ordered(self) -> OffsetRangeModel:
        """Require end_offset >= start_offset."""

        if self.end_offset < self.start_offset:
            raise ValueError("end_offset must not be smaller than start_offset")
        return self


class CriteriaModel(Closed):
    """Reprocess selection: items last seen in `[last_seen_from, last_seen_until)`."""

    sources: list[Source] | None = None
    last_seen_from: datetime
    last_seen_until: datetime

    @model_validator(mode="after")
    def _window(self) -> CriteriaModel:
        """Require timezone-aware, non-empty windows."""

        if self.last_seen_from.tzinfo is None or self.last_seen_until.tzinfo is None:
            raise ValueError("criteria timestamps must include a timezone")
        if self.last_seen_from >= self.last_seen_until:
            raise ValueError("last_seen_from must be earlier than last_seen_until")
        return self


class ScoreParameters(Closed):
    """TrendScore parameters of docs/trend.md section 12; a missing value makes the score null, never 0."""

    n_star: float | None = Field(default=None, gt=0)
    k_b: float | None = Field(default=None, gt=0)
    k_v: float | None = Field(default=None, gt=0)
    rho: float | None = Field(default=None, ge=0, le=1)
    w_b: float | None = Field(default=None, ge=0)
    w_v: float | None = Field(default=None, ge=0)
    w_s: float | None = Field(default=None, ge=0)
    # Ranking components of plan v0.8 3.5: platform coverage C and engagement E (scale k_e). With w_c and w_e unset
    # the v0.2 score of B, V and S is kept.
    k_e: float | None = Field(default=None, gt=0)
    w_c: float | None = Field(default=None, ge=0)
    w_e: float | None = Field(default=None, ge=0)

    @property
    def complete(self) -> bool:
        """Return True when every parameter of the v0.2 score is set."""

        return all(getattr(self, name) is not None for name in ("n_star", "k_b", "k_v", "rho", "w_b", "w_v", "w_s"))

    @property
    def extended(self) -> bool:
        """Return True when coverage and engagement take part in the score."""

        return self.complete and all(value is not None for value in (self.k_e, self.w_c, self.w_e))

    @model_validator(mode="after")
    def _weights(self) -> ScoreParameters:
        """Require weights summing to 1 once all of them are set."""

        weights = (self.w_b, self.w_v, self.w_s)
        extra = (self.w_c, self.w_e)
        if all(weight is not None for weight in weights + extra):
            if abs(sum(weights + extra) - 1) > 1e-6:
                raise ValueError("w_b + w_v + w_s + w_c + w_e must equal 1")
        elif all(weight is not None for weight in weights) and abs(sum(weights) - 1) > 1e-6:
            raise ValueError("w_b + w_v + w_s must equal 1")
        return self


class LifecycleParameters(Closed):
    """Thresholds of the three-valued conditions and trend status transitions (docs/trend.md sections 6-9).

    `mode` picks the trend lifecycle: "v1" moves the status on the direction between two 6-hour windows
    (the v0.2 rules, kept so older run snapshots replay their decisions); "v2" (ADR-0019) moves it on the
    topic's 24-hour share of collected documents against the share frozen when the trend opened, and keeps
    one trend across waves. The v2 thresholds below are unused in "v1".
    """

    min_items_enough_data: int = Field(ge=1, strict=True)
    min_channels_spread: int = Field(ge=1, strict=True)
    change_ratio: float = Field(gt=1)
    stable_observations: int = Field(ge=2, strict=True)
    falling_windows_to_end: int = Field(ge=1, strict=True)
    mode: Literal["v1", "v2"] = "v1"
    # A wave is falling once the 24h share drops to this fraction of its peak.
    dip_ratio: float = Field(default=0.67, gt=0, lt=1)
    # A falling or ended trend heats up again (next wave) at this multiple of its lowest share since the peak.
    rise_ratio: float = Field(default=1.5, gt=1)
    # A trend ends under the higher of end_factor x the pre-trend share and end_peak_fraction x the wave peak,
    # capped at half the dip threshold and confirmed across end_confirm_runs consecutive evaluations.
    end_factor: float = Field(default=1.25, gt=0)
    end_peak_fraction: float = Field(default=0.08, gt=0, lt=1)
    end_confirm_runs: int = Field(default=2, ge=1, strict=True)
    candidate_max_hours: int = Field(default=24, ge=1, strict=True)
    revive_days: int = Field(default=7, ge=1, strict=True)
    # Anti-greedy smoothing, dwell time, grace period and wave hysteresis (plan v0.9.14 Phase 1).
    # Neutral defaults preserve historical run replays; deploy/compose.yaml sets the v0.9.14 tuned values.
    share_ema_alpha: float = Field(default=1.0, gt=0, le=1)
    min_active_dwell_hours: int = Field(default=0, ge=0, strict=True)
    min_falling_hours: int = Field(default=0, ge=0, strict=True)
    wave_cooldown_hours: int = Field(default=0, ge=0, strict=True)
    wave_min_peak_fraction: float = Field(default=0.0, ge=0, lt=1)
    # Maximum number of waves a single trend may open before further revivals are blocked (0 = unlimited, plan v0.9.18).
    max_waves: int = Field(default=0, ge=0, strict=True)


class DetectionParameters(Closed):
    """Trend detection by seasonal baseline and Poisson z-score (docs/v0.3.0-plan.md sections 3.5, 3.9).

    Defaults are the values chosen by the 2026-11-19 backtest (experiments/trend-detection): z 6 picked on
    21-28/10 and confirmed on 28/10-04/11; the Backend config overrides them.
    `baseline_mode` "share" scales the baseline by the current collection volume, which cancels
    collection-wide changes (crawl recency bias, scraper outages); "count" compares raw counts.
    `min_baseline_total` is the minimum number of collected documents (across all topics) required in
    each historical baseline slot to treat that slot's share as reliable.
    `general_scope` decides what happens to topics the LLM scoped `GENERAL` (ongoing subjects):
    "allow" treats them like events, "block" never opens them, "raise" needs `general_z_threshold`
    (or `z_threshold` when higher) instead of `z_threshold`.
    """

    z_threshold: float = Field(default=6.0, gt=0)
    min_items: int = Field(default=10, ge=1, strict=True)
    min_channels: int = Field(default=3, ge=1, strict=True)
    baseline_days: int = Field(default=3, ge=1, strict=True)
    min_baseline_total: int = Field(default=50, ge=1, strict=True)
    baseline_mode: Literal["count", "share"] = "share"
    # "block" chosen by the 2026-11-23 backtest (experiments/trend-detection/reports/detect-series-v4-scope).
    general_scope: Literal["allow", "block", "raise"] = "block"
    general_z_threshold: float = Field(default=10.0, gt=0)
    # Under "block", an open trend ends once its topic's latest analyses were GENERAL this many times in a
    # row; 1 ends it at the first one. The LLM scope flips back and forth (v0.7 round 1), so 2 waits for one confirmation.
    general_end_analyses: int = Field(default=1, ge=1, strict=True)
    # When a topic counts as a container (GENERAL before its trend opened, ADR-0027), so that its trend ends at the
    # first GENERAL again. "latest" trusts the latest analysis before opening; "confident" also needs that GENERAL
    # with probability >= `container_min_probability` or `container_min_streak` GENERAL analyses in a row, because a
    # scope flip near the threshold made Halloween a container in bt-66k-v07r8 (plan v0.8 V8).
    container_rule: Literal["latest", "confident"] = "latest"
    container_min_probability: float = Field(default=0.7, gt=0, le=1)
    container_min_streak: int = Field(default=2, ge=1, strict=True)
    # Window lengths counted at each evaluation; empty uses the trend window. Several = detect if any detects.
    windows_hours: tuple[int, ...] = ()
    # Sustained-event gate: an LLM-confirmed EVENT topic with high 24h volume and wide channel spread opens
    # even when multi-day activity inflated its 3-day seasonal baseline and suppressed z below z_threshold.
    sustained_event_min_items_24h: int = Field(default=40, ge=1, strict=True)
    sustained_event_min_channels_24h: int = Field(default=10, ge=1, strict=True)
    # Soft cross-platform gate (plan v0.9.14 Phase 2): when a topic is dominated by a single platform
    # (`distinct_sources <= 1` or dominant share >= `single_source_dominance`), require stricter channels/z.
    # Neutral defaults (0 / 0.0) preserve historical run replays; deploy/compose.yaml sets tuned v0.9.14 values.
    single_source_dominance: float = Field(default=0.90, gt=0.5, le=1.0)
    single_source_min_channels: int = Field(default=0, ge=0, strict=True)
    single_source_z_bonus: float = Field(default=0.0, ge=0.0)
    # News syndication dampening / social resonance gate (plan v0.9.15 Phase 2, ADR-0055):
    # when news posts make up at least `news_dominant_share` of the window and non-news social posts
    # are below `news_dominant_min_social_items`, add `news_dominant_z_bonus` to the z threshold.
    # Neutral defaults (0 / 0.0) preserve historical run replays.
    news_dominant_share: float = Field(default=0.70, gt=0.5, le=1.0)
    news_dominant_min_social_items: int = Field(default=0, ge=0, strict=True)
    news_dominant_z_bonus: float = Field(default=0.0, ge=0.0)

    @field_validator("windows_hours")
    @classmethod
    def _daily_windows(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        """Require distinct window lengths that tile a day."""

        if any(hours < 1 or 24 % hours for hours in value) or len(set(value)) != len(value):
            raise ValueError("windows_hours must be distinct divisors of 24")
        return value


class ValleyCarveParameters(Closed):
    """Parameters of valley_carve clustering (ADR-0042, ADR-0048), snapshotted into every run.

    The first 28 fields mirror `ValleyCarveConfig` one to one; the `fragment_*` fields are the thresholds of
    `merge_repeated_story_fragments`; `min_topic_size` turns final clusters smaller than it into outliers.
    Defaults are the values production ran with before they became configurable, so runs without this block
    replay unchanged.
    """

    # Hybrid kNN + SNN graph.
    k: int = Field(default=20, ge=2, le=200, strict=True)
    lexical_weight: float = Field(default=0.35, ge=0, le=1)
    sim_min: float = Field(default=0.35, ge=0, le=1)
    graph_mode: Literal["snn", "mutual_snn", "symmetric", "mutual"] = "snn"
    snn_power: float = Field(default=1.0, gt=0, le=4)
    block_size: int = Field(default=512, ge=16, le=8192, strict=True)
    # TF-IDF vocabulary.
    min_df: int = Field(default=3, ge=1, le=1000, strict=True)
    max_df: float = Field(default=0.35, gt=0, le=1)
    max_features: int = Field(default=30000, ge=100, le=1_000_000, strict=True)
    # Stage 1: coarse Louvain + macro consolidation.
    coarse_res: float = Field(default=0.8, gt=0, le=10)
    coarse_merge_emb: float = Field(default=0.82, ge=0, le=1)
    coarse_merge_lex: float = Field(default=0.48, ge=0, le=1)
    coarse_merge_cond: float = Field(default=0.01, ge=0, le=1)
    # Stage 2: local CPM + density-valley carving.
    sub_gamma_cpm: float = Field(default=0.02, gt=0, le=1)
    sub_min_micro: int = Field(default=8, ge=1, le=1000, strict=True)
    sub_merge_cond: float = Field(default=0.10, ge=0, le=1)
    sub_merge_emb: float = Field(default=0.62, ge=0, le=1)
    sub_merge_lex: float = Field(default=0.22, ge=0, le=1)
    min_sub_size: int = Field(default=18, ge=2, le=5000, strict=True)
    max_carve_share: float = Field(default=0.80, gt=0, le=1)
    min_sub_cohesion: float = Field(default=0.81, ge=0, le=1)
    max_cond_r: float = Field(default=0.070, ge=0, le=1)
    max_emb_r: float = Field(default=0.88, ge=0, le=1)
    max_lex_r: float = Field(default=0.48, ge=0, le=1)
    # Cohesion gates that keep or drop uncarved coarse clusters and carved remainders.
    min_coarse_keep: int = Field(default=75, ge=2, le=100_000, strict=True)
    min_coarse_cohesion: float = Field(default=0.58, ge=0, le=1)
    keep_remainder_min_size: int = Field(default=60, ge=2, le=100_000, strict=True)
    min_remainder_cohesion: float = Field(default=0.45, ge=0, le=1)
    # Final size gate (plan v0.9.7 3.5): clusters with fewer documents become outliers.
    min_topic_size: int = Field(default=18, ge=2, le=5000, strict=True)
    # Same-story fragment consolidation (story_fragments.merge_repeated_story_fragments).
    fragment_min_emb: float = Field(default=0.79, ge=0, le=1)
    fragment_min_lex: float = Field(default=0.25, ge=0, le=1)
    fragment_min_duplicate_share: float = Field(default=0.50, gt=0, le=1)


class ProcessingParameters(Closed):
    """Processing parameters the Backend snapshots per run; retries reuse the same snapshot.

    Durations are whole hours. `coverage_start` overrides the collection start used to decide
    whether baseline windows are observable (needed for backtests on a one-off crawl).
    """

    max_item_age_hours: int = Field(ge=1, strict=True)
    cluster_window_hours: int = Field(ge=1, strict=True)
    trend_window_hours: int = Field(ge=1, strict=True)
    baseline_windows: int = Field(ge=1, strict=True)
    coverage_start: datetime | None = None
    analysis_mode: Literal["none", "topics_only", "full"] = "full"
    data_sources: list[Literal["threads", "tiktok", "youtube", "news", "facebook"]] | None = None
    discovery_scope: Literal["all", "seed_only"] = "all"
    min_cluster_size: int = Field(ge=2, strict=True)
    min_samples: int = Field(ge=1, strict=True)
    umap_neighbors: int = Field(ge=2, strict=True)
    umap_components: int = Field(ge=2, strict=True)
    seed: int = Field(ge=0, strict=True)
    topic_match_threshold: float = Field(gt=0, le=1)
    # How MATCH_TOPICS links clusters to topics: "centroid" (cosine of centroids, threshold above) or
    # "shared_items" (share of a cluster's content items that were the topic's members, v0.4 round 0b).
    topic_match_mode: Literal["centroid", "shared_items"] = "centroid"
    topic_match_min_overlap: float = Field(default=0.2, gt=0, le=1)
    # Two-sided continuation floor (ADR-0042): a cluster carrying less than this share of a topic's previous
    # members cannot inherit that topic's ID, stopping small events from hijacking container IDs; 0 disables it.
    topic_match_min_topic_share: float = Field(default=0.0, ge=0, le=1)
    # shared_items only (v0.7 round 3): a cluster left over by the one-to-one pass joins the topic it split
    # from when at least this share of its items were the topic's members; 0 keeps matching one-to-one.
    topic_join_min_overlap: float = Field(default=0.0, ge=0, le=1)
    # Minimum centred cosine between a joining cluster and the cluster that kept the topic; None disables it.
    topic_join_min_cos: float | None = Field(default=0.5, ge=-1, le=1)
    # Minimum lexical top-term cosine between a joining cluster and the kept cluster (ADR-0042); None disables it.
    topic_join_min_lex_cos: float | None = Field(default=None, ge=0, le=1)
    # shared_items only (v0.7 T5, ADR-0026): a cluster holding at least this many items, and
    # `topic_guard_min_share` of the cluster, from each of two or more topics hands their items back
    # instead of giving the whole cluster to one topic; 0 disables the merge guard.
    topic_guard_min_items: int = Field(default=0, ge=0, strict=True)
    topic_guard_min_share: float = Field(default=0.3, gt=0, le=1)
    # Merge guard trend rule (plan v0.9 section 3.5): a topic with an open trend that owns at least this many
    # items of a cluster another topic took gets them back, whatever its share; 0 disables the rule.
    topic_guard_trend_min_items: int = Field(default=0, ge=0, strict=True)
    # When the merge guard leaves fewer than this many unmoved remnant documents in a cluster, drop them to
    # outliers instead of creating a tiny residual topic (ADR-0042); 0 keeps remnants.
    topic_guard_drop_remnant_below: int = Field(default=0, ge=0, strict=True)
    # Separates topic spaces sharing one database (lab backtest series); None for production topics.
    topic_namespace: str | None = Field(default=None, min_length=1)
    # Named encoder from trend_contracts/embedding_profiles.json (plan v0.8 3.18); None keeps the worker default.
    embedding_profile: str | None = Field(default=None, min_length=1)
    # Named compose recipe from trend_contracts/compose_recipes.json (plan v0.8 3.19, ADR-0035); None keeps the default.
    compose_recipe: str | None = Field(default=None, min_length=1)
    # MANUAL: admins decide keyword proposals alone. LLM_ASSISTED: ANALYZE_TOPICS scores new proposals for them
    # (plan v0.8 3.7, ADR-0034).
    keyword_review_mode: Literal["MANUAL", "LLM_ASSISTED"] = "MANUAL"
    # Minimum centered cosine between a keyword-search result and its query; None disables the gate.
    query_relevance_min: float | None = Field(default=None, ge=-1, le=1)
    # Largest share of a run's selected documents one platform may hold (ADR-0045); the excess is dropped by a
    # stable per-item hash so the kept items stay the same across runs. None or 1 keeps every document; the server
    # seeds 0.5 from PROCESSING_SOURCE_MAX_SHARE.
    source_max_share: float | None = Field(default=None, gt=0, le=1)
    # Clustering algorithm (ADR-0042): "hdbscan" (UMAP + HDBSCAN, default) or "valley_carve" (two-scale
    # density-valley graph clustering on centered 1024-D embeddings + sparse TF-IDF SNN graph).
    clustering_method: Literal["hdbscan", "valley_carve"] = "hdbscan"
    # HDBSCAN cluster selection; None keeps "eom". "leaf" picks smaller, more homogeneous clusters.
    cluster_selection_method: Literal["eom", "leaf"] | None = None
    # Dimension reduction before HDBSCAN (plan v0.8 3.3): UMAP to `umap_components` dimensions (default), PCA to
    # `umap_components` dimensions, or none (HDBSCAN on the normalized embeddings). None keeps UMAP.
    reduction: Literal["umap", "pca", "none"] | None = None
    # Burst pass (plan v0.8 3.4, ADR-0036): a second HDBSCAN over outliers plus the last `burst_window_hours` of
    # documents with min_cluster_size = clamp(burst_alpha x documents in that window, 15, 40), so a small event
    # that bursts within a day gets its own cluster. Off unless "on".
    burst_mode: Literal["off", "on"] = "off"
    burst_alpha: float = Field(default=0.01, gt=0, le=1)
    burst_window_hours: int = Field(default=48, ge=1, le=168)
    # valley_carve only (ADR-0048); runs created before v0.9.7 carry no block and get the former hard-coded values.
    valley_carve: ValleyCarveParameters = Field(default_factory=ValleyCarveParameters)
    score: ScoreParameters
    lifecycle: LifecycleParameters
    # Runs created before v0.3 carry no detection block; they get the plan's starting values.
    detection: DetectionParameters = Field(default_factory=DetectionParameters)

    @field_validator("data_sources")
    @classmethod
    def _distinct_sources(cls, value: list[str] | None) -> list[str] | None:
        """Return all sources or a nonempty distinct subset; invalid subsets raise ValueError."""

        if value is not None and (not value or len(value) != len(set(value))):
            raise ValueError("data_sources must be null or a nonempty list of distinct sources")
        return value

    @field_validator("compose_recipe")
    @classmethod
    def _known_recipe(cls, value: str | None) -> str | None:
        """Reject a recipe the shipped catalogue does not define, before any step runs."""

        if value is not None and value not in load_recipes().recipes:
            raise ValueError(f"unknown compose recipe {value!r}; known: {', '.join(sorted(load_recipes().recipes))}")
        return value

    @field_validator("embedding_profile")
    @classmethod
    def _known_profile(cls, value: str | None) -> str | None:
        """Reject a profile the shipped catalogue does not define, before any step runs."""

        if value is not None and value not in load_profiles().profiles:
            raise ValueError(f"unknown embedding profile {value!r}")
        return value

    @model_validator(mode="after")
    def _windows(self) -> ProcessingParameters:
        """Keep clustering inside the item-age limit and the baseline inside the clustered span."""

        if self.cluster_window_hours > self.max_item_age_hours:
            raise ValueError("cluster_window_hours must not exceed max_item_age_hours")
        if self.trend_window_hours * (self.baseline_windows + 1) > self.cluster_window_hours:
            raise ValueError("trend_window_hours * (baseline_windows + 1) must fit in cluster_window_hours")
        if self.coverage_start is not None and self.coverage_start.tzinfo is None:
            raise ValueError("coverage_start must include a timezone")
        # Detection compares a window with the same slot on earlier days, so windows must tile a day.
        if 24 % self.trend_window_hours:
            raise ValueError("trend_window_hours must divide 24")
        widest = max(self.detection.windows_hours or (self.trend_window_hours,))
        if self.detection.baseline_days * 24 + widest > self.cluster_window_hours:
            raise ValueError("detection.baseline_days * 24 + the widest detection window must fit in cluster_window_hours")
        return self


class JobInput(Closed):
    """Everything a step needs; the Backend supplies it so the worker keeps no run history."""

    kind: JobKind
    previous_offsets: list[OffsetRangeModel] | None = None
    offsets: list[OffsetRangeModel] | None = None
    criteria: CriteriaModel | None = None
    evaluated_at: datetime | None = None
    parameters: ProcessingParameters | None = None

    @field_validator("evaluated_at")
    @classmethod
    def _aware(cls, value: datetime | None) -> datetime | None:
        """Require a timezone-aware evaluation time."""

        if value is not None and value.tzinfo is None:
            raise ValueError("evaluated_at must include a timezone")
        return value


class JobCommand(Closed):
    """One immutable step attempt dispatched by the Backend."""

    job_id: str
    run_id: str
    step: JobStep
    attempt_number: int = Field(ge=1, strict=True)
    input: JobInput

    @field_validator("job_id")
    @classmethod
    def _job_id(cls, value: str) -> str:
        """Require a canonical UUIDv7 job identity."""

        return _canonical_uuid(value, version=7, field="job_id")

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        """Require a canonical UUID run identity."""

        return _canonical_uuid(value, version=None, field="run_id")

    @model_validator(mode="after")
    def _input_matches_step(self) -> JobCommand:
        """Require exactly the input fields each step and kind consumes."""

        data = self.input
        provided = {name for name in ("previous_offsets", "offsets", "criteria", "evaluated_at", "parameters")
                    if getattr(data, name) is not None}
        if self.step == JobStep.SEAL_INPUT:
            expected = {JobKind.INGEST: {"previous_offsets"}, JobKind.REPROCESS: {"criteria"},
                        JobKind.EVALUATE: {"evaluated_at"}}[data.kind]
        elif self.step == JobStep.STORE_OBSERVATIONS:
            if data.kind != JobKind.INGEST:
                raise ValueError("STORE_OBSERVATIONS jobs belong to INGEST runs only")
            expected = {"offsets"}
        elif self.step in (JobStep.EXTRACT_OCR, JobStep.BUILD_DOCUMENTS):
            if data.kind == JobKind.EVALUATE:
                raise ValueError(f"{self.step} jobs do not belong to EVALUATE runs")
            expected = {"offsets"} if data.kind == JobKind.INGEST else {"criteria"}
        else:
            expected = {"evaluated_at", "parameters"}
        if provided != expected:
            raise ValueError(f"{self.step} for {data.kind} requires exactly: {', '.join(sorted(expected))}")
        return self


class ControlCommand(Closed):
    """Ordered cancellation request; pause and resume happen in the Backend between steps."""

    action: Literal["cancel"]
    control_revision: int = Field(gt=0, strict=True)


class JobResult(BaseModel):
    """Counters and step output of a completed job."""

    counts: dict[str, int]
    output: dict
    preprocessing_version: str


class JobError(BaseModel):
    """Stable failure code without an internal traceback."""

    code: str
    message: str


class JobSnapshot(BaseModel):
    """Authoritative in-memory status of one accepted job."""

    job_id: str
    run_id: str
    step: JobStep
    attempt_number: int
    state: JobState
    accepted_at: str
    started_at: str | None
    finished_at: str | None
    progress: dict[str, int] | None
    result: JobResult | None
    error: JobError | None
    snapshot_revision: int
    control_revision: int


def _canonical_uuid(value: str, *, version: int | None, field: str) -> str:
    """Validate canonical lowercase UUID text, optionally of one version."""

    try:
        parsed = UUID(value)
    except ValueError as error:
        raise ValueError(f"{field} must be a canonical UUID") from error
    if str(parsed) != value or (version is not None and parsed.version != version):
        raise ValueError(f"{field} must be a canonical UUID{'v' + str(version) if version else ''}")
    return value
