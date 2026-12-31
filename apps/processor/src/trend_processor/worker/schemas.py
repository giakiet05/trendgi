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
    REVIEW_TOPICS = "REVIEW_TOPICS"
    ANALYZE_TOPICS = "ANALYZE_TOPICS"
    DETECT_TRENDS = "DETECT_TRENDS"
    UPDATE_TRENDS = "UPDATE_TRENDS"


PROCESSING_STEPS = frozenset({JobStep.SELECT_DOCUMENTS, JobStep.EMBED_DOCUMENTS, JobStep.FILTER_OFF_QUERY,
                              JobStep.CLUSTER_DOCUMENTS, JobStep.MATCH_TOPICS, JobStep.REVIEW_TOPICS,
                              JobStep.ANALYZE_TOPICS, JobStep.DETECT_TRENDS, JobStep.UPDATE_TRENDS})


# Steps that record or read the last successful crawl of each source.
SOURCE_HEALTH_STEPS = frozenset({JobStep.SEAL_INPUT, JobStep.DETECT_TRENDS, JobStep.UPDATE_TRENDS})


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


class MatchingParameters(Closed):
    """Rules of MATCH_TOPICS: which clusters are kept and which existing topic they continue.

    With the LLM on, `llm_min_probability` decides every question. With the LLM off, or when a call fails, a cluster
    continues a topic only when both share rules hold. A post outside every cluster
    belongs to no topic.
    """

    # A cluster is foreign when fewer than this share of its sampled posts contain Vietnamese-specific letters.
    vietnamese_min_share: float = Field(default=0.30, ge=0, le=1)
    language_sample_posts: int = Field(default=100, ge=1, le=1000, strict=True)
    candidate_topics: int = Field(default=3, ge=1, le=5, strict=True)
    llm_sample_posts: int = Field(default=30, ge=5, le=100, strict=True)
    llm_min_probability: float = Field(default=0.70, gt=0.5, le=1)
    min_cluster_share: float = Field(default=0.70, gt=0, le=1)
    min_topic_share: float = Field(default=0.25, ge=0, le=1)
    # A cluster about to become a topic stays with the one this share of its posts came from, when the LLM finds the same
    # story at least this likely. A share of 1 all but switches the rule off.
    sticky_min_cluster_share: float = Field(default=0.50, gt=0, le=1)
    sticky_min_probability: float = Field(default=0.40, gt=0, le=1)
    # Cluster outliers and dropped clusters once more and ask about those hot enough to open a trend; needs the LLM.
    regroup_leftovers: Literal["on", "off"] = "on"
    regroup_min_cluster_size: int = Field(default=40, ge=10, strict=True)


class ReviewParameters(Closed):
    """Rules of REVIEW_TOPICS: which topics and pairs of topics the LLM checks again after matching.

    The rules only pick what to ask; `llm_min_probability` decides what happens. Without the LLM the step does nothing.
    """

    # Ask whether a topic still is about the matter it was created for, and take it down when it is not.
    check_matter: Literal["on", "off"] = "on"
    # Ask whether two topics are the same story, and merge them when they are.
    merge_duplicates: Literal["on", "off"] = "on"
    # A topic seen in fewer runs than this is checked as soon as its main cluster is dropped once.
    new_topic_runs: int = Field(default=4, ge=1, strict=True)
    # An older topic is checked every time its main cluster was dropped in this many runs in a row.
    dropped_runs: int = Field(default=4, ge=1, strict=True)
    # Whatever happens to its clusters, a topic is checked in the run that creates it and then once per this many runs.
    recheck_runs: int = Field(default=1, ge=1, strict=True)
    llm_sample_posts: int = Field(default=30, ge=5, le=100, strict=True)
    llm_min_probability: float = Field(default=0.70, gt=0.5, le=1)
    # Two topics are compared when their centered mean vectors are this alike or they held this share of posts in common.
    pair_min_similarity: float = Field(default=0.70, gt=0, le=1)
    pair_min_shared: float = Field(default=0.30, gt=0, le=1)
    # Once new topics have names, look for topics that carry the name of one story and merge them in the same run.
    merge_same_names: Literal["on", "off"] = "on"
    name_min_probability: float = Field(default=0.70, gt=0.5, le=1)


class FacetParameters(Closed):
    """Rules for dividing large topics into facets, at the end of ANALYZE_TOPICS."""

    enabled: Literal["on", "off"] = "on"
    # A smaller topic has no facets.
    min_topic_posts: int = Field(default=200, ge=20, strict=True)
    max_facets: int = Field(default=8, ge=2, le=12, strict=True)
    # Above this share of posts in no facet, the LLM is asked for more facets.
    max_other_share: float = Field(default=0.20, gt=0, le=1)
    posts_per_call: int = Field(default=20, ge=1, le=50, strict=True)
    # Posts a facet needs before it gets a summary and is shown, and new posts it needs before the next summary.
    min_facet_posts: int = Field(default=10, ge=1, strict=True)


class WritingParameters(Closed):
    """How much the model that writes may reason before it answers; None keeps the effort of the worker's environment."""

    # Identities, content and representative posts of topics. A new effort writes every current topic again.
    topic_effort: Literal["none", "low", "medium"] | None = None
    # Names and summaries of topic parts.
    facet_effort: Literal["none", "low", "medium"] | None = None


class TrendParameters(Closed):
    """Rules of DETECT_TRENDS and UPDATE_TRENDS; every count covers 24 hours of publish time ending at T."""

    open_min_posts: int = Field(default=40, ge=1, strict=True)
    open_min_channels: int = Field(default=10, ge=1, strict=True)
    open_min_sources: int = Field(default=3, ge=1, le=5, strict=True)
    # Applied only to topics the LLM has not confirmed as one story: 24h share against the mean of the days before.
    unconfirmed_min_growth: float = Field(default=1.5, ge=1)
    growth_baseline_days: int = Field(default=3, ge=1, le=6, strict=True)
    close_below_posts: int = Field(default=20, ge=1, strict=True)
    close_after_runs: int = Field(default=8, ge=1, strict=True)
    # A trend is EMERGING in its first runs, the opening one included, unless it is already losing posts.
    emerging_runs: int = Field(default=4, ge=1, strict=True)
    direction_min_change: float = Field(default=0.10, ge=0, lt=1)
    # A source is down after this long without a successful crawl, or when its 24h volume collapses.
    outage_after_hours: int = Field(default=12, ge=1, strict=True)
    outage_max_volume_ratio: float = Field(default=0.30, ge=0, lt=1)
    outage_baseline_days: int = Field(default=6, ge=1, le=6, strict=True)
    # A source silent for longer is treated as retired, so trends do not stay open forever.
    outage_ignore_after_days: int = Field(default=7, ge=1, strict=True)
    outage_posts_discount: int = Field(default=5, ge=0, strict=True)
    outage_min_open_posts: int = Field(default=30, ge=1, strict=True)

    @model_validator(mode="after")
    def _hysteresis(self) -> TrendParameters:
        """Keep closing below opening, so a topic near one threshold does not flap."""

        if self.close_below_posts >= self.outage_min_open_posts:
            raise ValueError("close_below_posts must be smaller than outage_min_open_posts")
        if self.outage_min_open_posts > self.open_min_posts:
            raise ValueError("outage_min_open_posts must not exceed open_min_posts")
        return self


class DocumentParameters(Closed):
    """Rules of BUILD_DOCUMENTS."""

    # Newest posts of a channel that decide which hashtags it puts on everything; those are removed from its texts.
    channel_history_posts: int = Field(default=500, ge=5, le=10000, strict=True)
    # Longest MongoDB outage the step waits out before it fails; 0 fails at once.
    mongo_wait_minutes: int = Field(default=10, ge=0, le=60, strict=True)


class ProcessingParameters(Closed):
    """Processing parameters the Backend snapshots per run; retries reuse the same snapshot."""

    # Analysis window: posts older than this at crawl time are never stored, and older posts leave the run.
    cluster_window_hours: int = Field(default=168, ge=48, le=336, strict=True)
    # "none" turns every LLM call of the run off (MATCH_TOPICS, REVIEW_TOPICS and ANALYZE_TOPICS); the pipeline still completes.
    analysis_mode: Literal["none", "full"] = "full"
    data_sources: list[Literal["threads", "tiktok", "youtube", "news", "facebook"]] | None = None
    discovery_scope: Literal["all", "seed_only"] = "all"
    # Minimum centered cosine between a keyword-search result and its query; None disables the gate.
    query_relevance_min: float | None = Field(default=0.21, ge=-1, le=1)
    min_cluster_size: int = Field(default=100, ge=2, strict=True)
    min_samples: int = Field(default=5, ge=1, strict=True)
    umap_neighbors: int = Field(default=10, ge=2, strict=True)
    umap_components: int = Field(default=5, ge=2, strict=True)
    seed: int = Field(default=42, ge=0, strict=True)
    # HDBSCAN cluster selection; "leaf" picks smaller, more homogeneous clusters.
    cluster_selection_method: Literal["eom", "leaf"] = "eom"
    # Dimension reduction before HDBSCAN: UMAP, PCA to `umap_components` dimensions, or none.
    reduction: Literal["umap", "pca", "none"] = "umap"
    # Second HDBSCAN pass over outliers plus recent documents (ADR-0036); off by default.
    burst_mode: Literal["off", "on"] = "off"
    burst_alpha: float = Field(default=0.01, gt=0, le=1)
    burst_window_hours: int = Field(default=48, ge=1, le=168)
    matching: MatchingParameters = Field(default_factory=MatchingParameters)
    review: ReviewParameters = Field(default_factory=ReviewParameters)
    trend: TrendParameters = Field(default_factory=TrendParameters)
    facets: FacetParameters = Field(default_factory=FacetParameters)
    writing: WritingParameters = Field(default_factory=WritingParameters)
    documents: DocumentParameters = Field(default_factory=DocumentParameters)
    # Separates topic spaces sharing one database (backtest series); None for production topics.
    topic_namespace: str | None = Field(default=None, min_length=1)
    # Named encoder from trend_contracts/embedding_profiles.json; None keeps the worker default.
    embedding_profile: str | None = Field(default=None, min_length=1)
    # Named compose recipe from trend_contracts/compose_recipes.json (ADR-0035); None keeps the default.
    compose_recipe: str | None = Field(default=None, min_length=1)
    # MANUAL: admins decide keyword proposals alone. LLM_ASSISTED: ANALYZE_TOPICS scores new proposals (ADR-0034).
    keyword_review_mode: Literal["MANUAL", "LLM_ASSISTED"] = "MANUAL"
    # How many times the backend automatically retries an interrupted step after JOB_LOST (0 disables).
    auto_retry_job_lost: int = Field(default=1, ge=0, le=3, strict=True)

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
        """Require the window to cover today plus every baseline day the trend rules compare against."""

        days = max(self.trend.growth_baseline_days, self.trend.outage_baseline_days, 1)
        if (days + 1) * 24 > self.cluster_window_hours:
            raise ValueError("the trend baseline days plus one must fit in cluster_window_hours")
        return self


class JobInput(Closed):
    """Everything a step needs; the Backend supplies it so the worker keeps no run history."""

    kind: JobKind
    previous_offsets: list[OffsetRangeModel] | None = None
    offsets: list[OffsetRangeModel] | None = None
    criteria: CriteriaModel | None = None
    evaluated_at: datetime | None = None
    parameters: ProcessingParameters | None = None
    # Last successful crawl per source when the run was sealed; missing means every source counts as alive
    # (past evaluations, test datasets and runs created before the field existed).
    source_last_success: dict[Source, datetime] | None = None

    @field_validator("source_last_success")
    @classmethod
    def _aware_success(cls, value: dict[Source, datetime] | None) -> dict[Source, datetime] | None:
        """Require timezone-aware crawl times."""

        if value is not None and any(moment.tzinfo is None for moment in value.values()):
            raise ValueError("source_last_success timestamps must include a timezone")
        return value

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
            expected = {"offsets", "parameters"}
        elif self.step in (JobStep.EXTRACT_OCR, JobStep.BUILD_DOCUMENTS):
            if data.kind == JobKind.EVALUATE:
                raise ValueError(f"{self.step} jobs do not belong to EVALUATE runs")
            expected = {"offsets"} if data.kind == JobKind.INGEST else {"criteria"}
            if self.step == JobStep.BUILD_DOCUMENTS and data.parameters is not None:
                # Runs without a Processing stage have no parameters; the step then uses the defaults.
                expected.add("parameters")
        else:
            expected = {"evaluated_at", "parameters"}
        if data.source_last_success is not None and self.step not in SOURCE_HEALTH_STEPS:
            raise ValueError(f"{self.step} does not use source_last_success")
        if provided != expected:
            raise ValueError(f"{self.step} for {data.kind} requires exactly: {', '.join(sorted(expected))}")
        return self


class ControlCommand(Closed):
    """Ordered cancellation request; pause and resume happen in the Backend between steps."""

    action: Literal["cancel"]
    control_revision: int = Field(gt=0, strict=True)


class JobResult(BaseModel):
    """Counters, step output and peak resident memory of a completed job."""

    counts: dict[str, int]
    output: dict
    preprocessing_version: str
    peak_rss_mb: int | None = None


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
