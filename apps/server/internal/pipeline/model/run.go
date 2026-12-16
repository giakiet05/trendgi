package model

import (
	"encoding/json"
	"slices"
	"time"
)

// Kind selects which pipeline definition a run follows.
type Kind string

// Pipeline kinds.
const (
	KindIngest    Kind = "INGEST"
	KindReprocess Kind = "REPROCESS"
	// KindEvaluate runs only the Processing stage at a chosen evaluation time (backtests).
	KindEvaluate Kind = "EVALUATE"
)

// IsValid reports whether the kind is defined.
func (k Kind) IsValid() bool { return k == KindIngest || k == KindReprocess || k == KindEvaluate }

// RunStatus is the aggregate run state; it mirrors scraper run states.
type RunStatus string

// Run statuses.
const (
	RunQueued          RunStatus = "QUEUED"
	RunRunning         RunStatus = "RUNNING"
	RunPauseRequested  RunStatus = "PAUSE_REQUESTED"
	RunPaused          RunStatus = "PAUSED"
	RunResumeRequested RunStatus = "RESUME_REQUESTED"
	RunCancelRequested RunStatus = "CANCEL_REQUESTED"
	RunCancelled       RunStatus = "CANCELLED"
	RunCompleted       RunStatus = "COMPLETED"
	RunFailed          RunStatus = "FAILED"
	RunUnknown         RunStatus = "UNKNOWN"
)

// ActiveRunStatuses keep the single pipeline lock and are reconciled by the tracker.
func ActiveRunStatuses() []RunStatus {
	return []RunStatus{RunQueued, RunRunning, RunPauseRequested, RunPaused, RunResumeRequested, RunCancelRequested}
}

// IsActive reports whether the run still holds the pipeline lock.
func (s RunStatus) IsActive() bool { return slices.Contains(ActiveRunStatuses(), s) }

// IsValid reports whether the status belongs to the public contract.
func (s RunStatus) IsValid() bool {
	return s.IsActive() || s == RunCancelled || s == RunCompleted || s == RunFailed || s == RunUnknown
}

// StepStatus is the state of one step; attempts use the same values.
type StepStatus string

// Step statuses.
const (
	StepPending         StepStatus = "PENDING"
	StepQueued          StepStatus = "QUEUED"
	StepRunning         StepStatus = "RUNNING"
	StepCancelRequested StepStatus = "CANCEL_REQUESTED"
	StepCompleted       StepStatus = "COMPLETED"
	StepFailed          StepStatus = "FAILED"
	StepCancelled       StepStatus = "CANCELLED"
	StepUnknown         StepStatus = "UNKNOWN"
)

// IsInFlight reports whether a worker job may still be executing.
func (s StepStatus) IsInFlight() bool {
	return s == StepQueued || s == StepRunning || s == StepCancelRequested
}

// Stage groups steps in the CI-style view.
type Stage string

// Stages.
const (
	StagePreprocessing Stage = "PREPROCESSING"
	StageProcessing    Stage = "PROCESSING"
)

// StepName identifies a worker step.
type StepName string

// Steps implemented by the Processor worker. Runs created before a step was
// retired (for example DISCOVER_TOPICS) keep its name in their stored history.
const (
	StepSealInput         StepName = "SEAL_INPUT"
	StepStoreObservations StepName = "STORE_OBSERVATIONS"
	// StepExtractOcr reads text in archived images; the worker skips it while OCR is not configured.
	StepExtractOcr       StepName = "EXTRACT_OCR"
	StepBuildDocuments   StepName = "BUILD_DOCUMENTS"
	StepSelectDocuments  StepName = "SELECT_DOCUMENTS"
	StepEmbedDocuments   StepName = "EMBED_DOCUMENTS"
	StepFilterOffQuery   StepName = "FILTER_OFF_QUERY"
	StepClusterDocuments StepName = "CLUSTER_DOCUMENTS"
	StepMatchTopics      StepName = "MATCH_TOPICS"
	StepAnalyzeTopics    StepName = "ANALYZE_TOPICS"
	StepEvaluateTrends   StepName = "EVALUATE_TRENDS"
	StepAnalyzeTrends    StepName = "ANALYZE_TRENDS"
)

// processingSteps is the ordered Processing stage of every pipeline kind.
var processingSteps = []StepName{
	StepSelectDocuments, StepEmbedDocuments, StepFilterOffQuery, StepClusterDocuments,
	StepMatchTopics, StepAnalyzeTopics, StepEvaluateTrends, StepAnalyzeTrends,
}

// IsProcessing reports whether the step belongs to the Processing stage (input: evaluated_at + parameters).
func (s StepName) IsProcessing() bool { return slices.Contains(processingSteps, s) }

// StageDefinition lists the ordered steps of one stage.
type StageDefinition struct {
	Stage Stage
	Steps []StepName
}

// Definition returns the ordered stages of a pipeline kind. Processing steps are
// included only when Processing is enabled; otherwise the stage stays empty ("Not configured").
func Definition(kind Kind, processing bool) []StageDefinition {
	preprocessing := []StepName{StepSealInput, StepStoreObservations, StepExtractOcr, StepBuildDocuments}
	switch kind {
	case KindReprocess:
		preprocessing = []StepName{StepSealInput, StepExtractOcr, StepBuildDocuments}
	case KindEvaluate:
		preprocessing = []StepName{StepSealInput}
	}
	var steps []StepName
	if processing {
		steps = slices.Clone(processingSteps)
	}
	return []StageDefinition{{Stage: StagePreprocessing, Steps: preprocessing}, {Stage: StageProcessing, Steps: steps}}
}

// Offset is one sealed half-open Kafka range.
type Offset struct {
	Topic       string `bson:"topic" json:"topic"`
	Partition   int64  `bson:"partition" json:"partition"`
	StartOffset int64  `bson:"start_offset" json:"start_offset"`
	EndOffset   int64  `bson:"end_offset" json:"end_offset"`
}

// Criteria selects items last seen in `[LastSeenFrom, LastSeenUntil)` for reprocessing.
type Criteria struct {
	Sources       []string  `bson:"sources" json:"sources"`
	LastSeenFrom  time.Time `bson:"last_seen_from" json:"last_seen_from"`
	LastSeenUntil time.Time `bson:"last_seen_until" json:"last_seen_until"`
}

// Sealed is the frozen input produced by SEAL_INPUT; retries reuse it unchanged.
type Sealed struct {
	Offsets     []Offset   `bson:"offsets"`
	Criteria    *Criteria  `bson:"criteria"`
	EvaluatedAt *time.Time `bson:"evaluated_at"`
}

// RunError summarizes why a step or run failed.
type RunError struct {
	Code    string `bson:"code" json:"code"`
	Message string `bson:"message" json:"message"`
}

// Attempt is one dispatched worker job for one step.
type Attempt struct {
	Number           int64            `bson:"number"`
	JobID            string           `bson:"job_id"`
	Status           StepStatus       `bson:"status"`
	Input            json.RawMessage  `bson:"input"`
	DispatchedAt     time.Time        `bson:"dispatched_at"`
	AcceptedAt       *time.Time       `bson:"accepted_at"`
	StartedAt        *time.Time       `bson:"started_at"`
	FinishedAt       *time.Time       `bson:"finished_at"`
	Progress         map[string]int64 `bson:"progress"`
	Counts           map[string]int64 `bson:"counts"`
	Error            *RunError        `bson:"error"`
	SnapshotRevision int64            `bson:"snapshot_revision"`
	CancelRevision   int64            `bson:"cancel_revision"`
	UnavailableSince *time.Time       `bson:"unavailable_since"`
}

// Step is the state and attempt history of one pipeline step.
type Step struct {
	Name     StepName   `bson:"name"`
	Stage    Stage      `bson:"stage"`
	Status   StepStatus `bson:"status"`
	Attempts []Attempt  `bson:"attempts"`
}

// LastAttempt returns the newest attempt or nil.
func (s *Step) LastAttempt() *Attempt {
	if len(s.Attempts) == 0 {
		return nil
	}
	return &s.Attempts[len(s.Attempts)-1]
}

// PipelineRun is one Backend-owned pipeline execution; the Backend is its sole writer.
type PipelineRun struct {
	ID        string `bson:"_id"`
	CommandID string `bson:"command_id"`
	Lock      string `bson:"lock"`
	Kind      Kind   `bson:"kind"`
	Trigger   string `bson:"trigger"`
	// ScheduledFor is the schedule slot a SCHEDULED run serves; nil for manual runs.
	ScheduledFor *time.Time `bson:"scheduled_for,omitempty"`
	Status       RunStatus  `bson:"status"`
	Criteria     *Criteria  `bson:"criteria"`
	// EvaluatedAt is the requested evaluation time of an EVALUATE run.
	EvaluatedAt *time.Time `bson:"evaluated_at"`
	// Parameters is the Processing snapshot taken at creation; retries reuse it unchanged.
	Parameters *ProcessingParameters `bson:"parameters"`
	// ConfigRevision is the stored processing configuration the snapshot came from (0: environment values, or a run before v0.6).
	ConfigRevision int64 `bson:"config_revision,omitempty"`
	// Overrides are the parameters this run replaced on top of that configuration, with both values.
	Overrides            []ConfigChange `bson:"overrides,omitempty"`
	Sealed               *Sealed        `bson:"sealed"`
	PreprocessingVersion string         `bson:"preprocessing_version"`
	Steps                []Step         `bson:"steps"`
	ControlRevision      int64          `bson:"control_revision"`
	ControlAction        string         `bson:"control_action"`
	ControlRequestedAt   *time.Time     `bson:"control_requested_at"`
	Error                *RunError      `bson:"error"`
	RequestedAt          time.Time      `bson:"requested_at"`
	StartedAt            *time.Time     `bson:"started_at"`
	FinishedAt           *time.Time     `bson:"finished_at"`
	UpdatedAt            time.Time      `bson:"updated_at"`
	Revision             int64          `bson:"revision"`
}

// LockValue is the constant every run stores so a partial unique index admits one active run.
const LockValue = "pipeline"

// Run triggers: who asked for a run.
const (
	TriggerManual    = "MANUAL"
	TriggerScheduled = "SCHEDULED"
)

// NewRun builds a QUEUED run with every defined step PENDING; nil parameters leave Processing out.
func NewRun(id, commandID string, kind Kind, criteria *Criteria, evaluatedAt *time.Time, parameters *ProcessingParameters, now time.Time) PipelineRun {
	steps := []Step{}
	for _, stage := range Definition(kind, parameters != nil) {
		for _, name := range stage.Steps {
			steps = append(steps, Step{Name: name, Stage: stage.Stage, Status: StepPending, Attempts: []Attempt{}})
		}
	}
	return PipelineRun{ID: id, CommandID: commandID, Lock: LockValue, Kind: kind, Trigger: TriggerManual, Status: RunQueued,
		Criteria: criteria, EvaluatedAt: evaluatedAt, Parameters: parameters, Steps: steps, RequestedAt: now, UpdatedAt: now, Revision: 1}
}

// CurrentStep returns the first step that is not COMPLETED, or nil when all completed.
func (r *PipelineRun) CurrentStep() *Step {
	for i := range r.Steps {
		if r.Steps[i].Status != StepCompleted {
			return &r.Steps[i]
		}
	}
	return nil
}

// RetiredStep returns the current step when it is no longer part of the run's
// pipeline definition (a step removed after the run was created), or nil otherwise.
// Such a run cannot be retried because the worker no longer implements the step.
func (r *PipelineRun) RetiredStep() *Step {
	step := r.CurrentStep()
	if step == nil {
		return nil
	}
	for _, stage := range Definition(r.Kind, r.Parameters != nil) {
		if slices.Contains(stage.Steps, step.Name) {
			return nil
		}
	}
	return step
}

// SameCommand reports whether a replayed create request matches this run's intent.
func (r *PipelineRun) SameCommand(kind Kind, criteria *Criteria, evaluatedAt *time.Time) bool {
	if r.Kind != kind || (r.Criteria == nil) != (criteria == nil) || (r.EvaluatedAt == nil) != (evaluatedAt == nil) {
		return false
	}
	if evaluatedAt != nil && !r.EvaluatedAt.Equal(*evaluatedAt) {
		return false
	}
	if criteria == nil {
		return true
	}
	return r.Criteria.LastSeenFrom.Equal(criteria.LastSeenFrom) && r.Criteria.LastSeenUntil.Equal(criteria.LastSeenUntil) &&
		slices.Equal(r.Criteria.Sources, criteria.Sources)
}

// Control actions accepted by the public API.
const (
	ActionPause  = "pause"
	ActionResume = "resume"
	ActionCancel = "cancel"
	ActionRetry  = "retry"
)

// ControlTransition validates a user action and returns the requested status.
//
// Pause takes effect at the next step boundary; retry re-queues a FAILED or
// UNKNOWN run at the step that did not complete. CANCELLED is final.
func ControlTransition(status RunStatus, action string) (RunStatus, error) {
	switch action {
	case ActionPause:
		if status == RunRunning || status == RunQueued {
			return RunPauseRequested, nil
		}
	case ActionResume:
		if status == RunPaused {
			return RunResumeRequested, nil
		}
	case ActionCancel:
		if status.IsActive() && status != RunCancelRequested {
			return RunCancelRequested, nil
		}
	case ActionRetry:
		if status == RunFailed || status == RunUnknown {
			return RunQueued, nil
		}
	}
	return status, ErrControlConflict
}

// RunListOptions is the closed run-history filter.
type RunListOptions struct {
	Kind       Kind
	Status     RunStatus
	PageNumber int64
	PageSize   int64
}

// ValidateRunListOptions rejects unknown enum values and invalid paging.
func ValidateRunListOptions(o RunListOptions) error {
	if o.Kind != "" && !o.Kind.IsValid() {
		return NewValidationError("filter[kind]", "must be INGEST, REPROCESS or EVALUATE")
	}
	if o.Status != "" && !o.Status.IsValid() {
		return NewValidationError("filter[status]", "is not a pipeline run status")
	}
	return validatePage(o.PageNumber, o.PageSize)
}

// RunSummary adds pipeline runs and the Kafka ingest backlog to the data summary.
type RunSummary struct {
	Data      Summary
	LatestRun *PipelineRun
	ActiveRun *PipelineRun
	Backlog   Backlog
}

// ScoreParameters are the optional TrendScore parameters; nil values make scores null on the worker.
type ScoreParameters struct {
	NStar *float64 `bson:"n_star" json:"n_star"`
	KB    *float64 `bson:"k_b" json:"k_b"`
	KV    *float64 `bson:"k_v" json:"k_v"`
	Rho   *float64 `bson:"rho" json:"rho"`
	WB    *float64 `bson:"w_b" json:"w_b"`
	WV    *float64 `bson:"w_v" json:"w_v"`
	WS    *float64 `bson:"w_s" json:"w_s"`
	// KE, WC and WE add engagement and platform coverage to the score (plan v0.8 3.5); omitted when unset.
	KE *float64 `bson:"k_e,omitempty" json:"k_e,omitempty"`
	WC *float64 `bson:"w_c,omitempty" json:"w_c,omitempty"`
	WE *float64 `bson:"w_e,omitempty" json:"w_e,omitempty"`
}

// LifecycleParameters are the condition and status-transition thresholds.
type LifecycleParameters struct {
	MinItemsEnoughData  int64   `bson:"min_items_enough_data" json:"min_items_enough_data"`
	MinChannelsSpread   int64   `bson:"min_channels_spread" json:"min_channels_spread"`
	ChangeRatio         float64 `bson:"change_ratio" json:"change_ratio"`
	StableObservations  int64   `bson:"stable_observations" json:"stable_observations"`
	FallingWindowsToEnd int64   `bson:"falling_windows_to_end" json:"falling_windows_to_end"`
	// Mode and the share-based thresholds below are omitted on runs created before lifecycle v2
	// (ADR-0019); the worker then runs the v1 lifecycle.
	Mode              string  `bson:"mode,omitempty" json:"mode,omitempty"`
	DipRatio          float64 `bson:"dip_ratio,omitempty" json:"dip_ratio,omitempty"`
	RiseRatio         float64 `bson:"rise_ratio,omitempty" json:"rise_ratio,omitempty"`
	EndFactor         float64 `bson:"end_factor,omitempty" json:"end_factor,omitempty"`
	EndPeakFraction   float64 `bson:"end_peak_fraction,omitempty" json:"end_peak_fraction,omitempty"`
	EndConfirmRuns      int64   `bson:"end_confirm_runs,omitempty" json:"end_confirm_runs,omitempty"`
	CandidateMaxHours   int64   `bson:"candidate_max_hours,omitempty" json:"candidate_max_hours,omitempty"`
	ReviveDays          int64   `bson:"revive_days,omitempty" json:"revive_days,omitempty"`
	ShareEMAAlpha       float64 `bson:"share_ema_alpha,omitempty" json:"share_ema_alpha,omitempty"`
	MinActiveDwellHours int64   `bson:"min_active_dwell_hours,omitempty" json:"min_active_dwell_hours"`
	MinFallingHours     int64   `bson:"min_falling_hours,omitempty" json:"min_falling_hours"`
	WaveCooldownHours   int64   `bson:"wave_cooldown_hours,omitempty" json:"wave_cooldown_hours"`
	WaveMinPeakFraction float64 `bson:"wave_min_peak_fraction,omitempty" json:"wave_min_peak_fraction"`
	MaxWaves            int64   `bson:"max_waves,omitempty" json:"max_waves"`
}

// DetectionParameters are the trend detection parameters (seasonal baseline and Poisson z-score).
type DetectionParameters struct {
	ZThreshold       float64 `bson:"z_threshold" json:"z_threshold"`
	MinItems         int64   `bson:"min_items" json:"min_items"`
	MinChannels      int64   `bson:"min_channels" json:"min_channels"`
	BaselineDays     int64   `bson:"baseline_days" json:"baseline_days"`
	MinBaselineTotal int64   `bson:"min_baseline_total" json:"min_baseline_total"`
	BaselineMode     string  `bson:"baseline_mode" json:"baseline_mode"`
	// GeneralScope and GeneralZThreshold are empty/zero on runs made before v0.4; the worker then applies its starting values.
	GeneralScope      string  `bson:"general_scope,omitempty" json:"general_scope,omitempty"`
	GeneralZThreshold float64 `bson:"general_z_threshold,omitempty" json:"general_z_threshold,omitempty"`
	// GeneralEndAnalyses is how many GENERAL analyses in a row end an open trend under block; 0 leaves the worker default (1).
	GeneralEndAnalyses int64 `bson:"general_end_analyses,omitempty" json:"general_end_analyses,omitempty"`
	// ContainerRule decides when a topic counts as a container before its trend opens (ADR-0027, plan v0.8 V8):
	// "latest" trusts the newest analysis, "confident" also needs ContainerMinProbability or ContainerMinStreak.
	// Empty or zero values leave the worker defaults (latest, 0.7, 2).
	ContainerRule           string  `bson:"container_rule,omitempty" json:"container_rule,omitempty"`
	ContainerMinProbability float64 `bson:"container_min_probability,omitempty" json:"container_min_probability,omitempty"`
	ContainerMinStreak      int64   `bson:"container_min_streak,omitempty" json:"container_min_streak,omitempty"`
	// SustainedEventMinItems24h and SustainedEventMinChannels24h open large multi-day EVENT topics; 0 leaves worker defaults.
	SustainedEventMinItems24h    int64   `bson:"sustained_event_min_items_24h,omitempty" json:"sustained_event_min_items_24h,omitempty"`
	SustainedEventMinChannels24h int64   `bson:"sustained_event_min_channels_24h,omitempty" json:"sustained_event_min_channels_24h,omitempty"`
	SingleSourceDominance        float64 `bson:"single_source_dominance,omitempty" json:"single_source_dominance,omitempty"`
	SingleSourceMinChannels      int64   `bson:"single_source_min_channels,omitempty" json:"single_source_min_channels"`
	SingleSourceZBonus           float64 `bson:"single_source_z_bonus,omitempty" json:"single_source_z_bonus"`
	NewsDominantShare            float64 `bson:"news_dominant_share,omitempty" json:"news_dominant_share,omitempty"`
	NewsDominantMinSocialItems   int64   `bson:"news_dominant_min_social_items,omitempty" json:"news_dominant_min_social_items"`
	NewsDominantZBonus           float64 `bson:"news_dominant_z_bonus,omitempty" json:"news_dominant_z_bonus"`
}

// ProcessingParameters is the worker's closed `parameters` input (durations in whole hours).
type ProcessingParameters struct {
	// AnalysisMode selects none, topics_only or full LLM analysis; empty preserves full analysis.
	AnalysisMode string `bson:"analysis_mode,omitempty" json:"analysis_mode,omitempty"`
	// DataSources limits every analytical document population; nil includes all supported sources.
	DataSources []string `bson:"data_sources,omitempty" json:"data_sources,omitempty"`
	// DiscoveryScope selects all documents or seed discoveries only; empty includes all discoveries.
	DiscoveryScope      string     `bson:"discovery_scope,omitempty" json:"discovery_scope,omitempty"`
	MaxItemAgeHours     int64      `bson:"max_item_age_hours" json:"max_item_age_hours"`
	ClusterWindowHours  int64      `bson:"cluster_window_hours" json:"cluster_window_hours"`
	TrendWindowHours    int64      `bson:"trend_window_hours" json:"trend_window_hours"`
	BaselineWindows     int64      `bson:"baseline_windows" json:"baseline_windows"`
	CoverageStart       *time.Time `bson:"coverage_start" json:"coverage_start"`
	MinClusterSize      int64      `bson:"min_cluster_size" json:"min_cluster_size"`
	MinSamples          int64      `bson:"min_samples" json:"min_samples"`
	UMAPNeighbors       int64      `bson:"umap_neighbors" json:"umap_neighbors"`
	UMAPComponents      int64      `bson:"umap_components" json:"umap_components"`
	Seed                int64      `bson:"seed" json:"seed"`
	TopicMatchThreshold float64    `bson:"topic_match_threshold" json:"topic_match_threshold"`
	// TopicMatchMode and TopicMatchMinOverlap are omitted on runs created before v0.4 round 0b;
	// the worker then matches by centroid.
	TopicMatchMode       string  `bson:"topic_match_mode,omitempty" json:"topic_match_mode,omitempty"`
	TopicMatchMinOverlap float64 `bson:"topic_match_min_overlap,omitempty" json:"topic_match_min_overlap,omitempty"`
	// TopicMatchMinTopicShare requires a continuing cluster to hold at least this share of the topic's previous
	// items (ADR-0042); nil or 0 disables the two-sided continuation floor.
	TopicMatchMinTopicShare *float64 `bson:"topic_match_min_topic_share,omitempty" json:"topic_match_min_topic_share,omitempty"`
	// TopicJoinMinOverlap lets split parts of a topic join it (shared_items, v0.7 round 3); 0 or nil keeps
	// matching one-to-one. TopicJoinMinCos is the join's cosine guard; nil leaves the worker default (0.5).
	TopicJoinMinOverlap *float64 `bson:"topic_join_min_overlap,omitempty" json:"topic_join_min_overlap,omitempty"`
	TopicJoinMinCos     *float64 `bson:"topic_join_min_cos,omitempty" json:"topic_join_min_cos,omitempty"`
	// TopicJoinMinLexCos is the lexical top-term cosine guard of the split join (ADR-0042); nil disables it.
	TopicJoinMinLexCos *float64 `bson:"topic_join_min_lex_cos,omitempty" json:"topic_join_min_lex_cos,omitempty"`
	// TopicGuardMinItems and TopicGuardMinShare configure the merge guard (shared_items, v0.7 T5, ADR-0026);
	// nil or 0 items leaves it off, nil share leaves the worker default (0.3).
	TopicGuardMinItems *int64   `bson:"topic_guard_min_items,omitempty" json:"topic_guard_min_items,omitempty"`
	TopicGuardMinShare *float64 `bson:"topic_guard_min_share,omitempty" json:"topic_guard_min_share,omitempty"`
	// TopicGuardTrendMinItems lets a topic with an open trend reclaim its posts from a cluster another topic
	// took, whatever their share (plan v0.9 3.5); nil or 0 leaves the rule off.
	TopicGuardTrendMinItems *int64 `bson:"topic_guard_trend_min_items,omitempty" json:"topic_guard_trend_min_items,omitempty"`
	// TopicGuardDropRemnantBelow drops unmoved remnants of a guarded cluster below this count to outliers (ADR-0042).
	TopicGuardDropRemnantBelow *int64 `bson:"topic_guard_drop_remnant_below,omitempty" json:"topic_guard_drop_remnant_below,omitempty"`
	// TopicNamespace is set only on runs of a backtest series (ADR-0020): their topics and trends live apart from live ones.
	TopicNamespace string `bson:"topic_namespace,omitempty" json:"topic_namespace,omitempty"`
	// EmbeddingProfile names the encoder profile (plan v0.8 3.18); empty leaves the worker's default profile.
	EmbeddingProfile string `bson:"embedding_profile,omitempty" json:"embedding_profile,omitempty"`
	// ComposeRecipe names how the run composes its embedding text from document parts (plan v0.8 3.19,
	// ADR-0035); empty leaves the worker's default recipe.
	ComposeRecipe string `bson:"compose_recipe,omitempty" json:"compose_recipe,omitempty"`
	// ClusteringMethod selects "hdbscan" (default) or "valley_carve" (ADR-0042); empty leaves HDBSCAN.
	ClusteringMethod string `bson:"clustering_method,omitempty" json:"clustering_method,omitempty"`
	// Reduction is umap, pca or none (plan v0.8 3.3); empty leaves UMAP.
	Reduction string `bson:"reduction,omitempty" json:"reduction,omitempty"`
	// BurstMode turns the second, small-cluster HDBSCAN on ("on") or off (plan v0.8 3.4, ADR-0036); empty leaves it off.
	BurstMode string `bson:"burst_mode,omitempty" json:"burst_mode,omitempty"`
	// BurstAlpha scales the burst pass min_cluster_size with the documents of its window; nil leaves the worker default.
	BurstAlpha *float64 `bson:"burst_alpha,omitempty" json:"burst_alpha,omitempty"`
	// BurstWindowHours is the recent window the burst pass looks at; nil leaves the worker default (48).
	BurstWindowHours *int64 `bson:"burst_window_hours,omitempty" json:"burst_window_hours,omitempty"`
	// ValleyCarve holds the valley_carve parameters (ADR-0048); nil on runs created before v0.9.7, which ran with
	// DefaultValleyCarveParameters.
	ValleyCarve *ValleyCarveParameters `bson:"valley_carve,omitempty" json:"valley_carve,omitempty"`
	// KeywordReviewMode is MANUAL or LLM_ASSISTED (plan v0.8 3.7, ADR-0034); empty leaves the worker default (MANUAL).
	KeywordReviewMode string `bson:"keyword_review_mode,omitempty" json:"keyword_review_mode,omitempty"`
	// SourceMaxShare caps one platform's share of a run's selected documents (ADR-0045); 1 keeps every document
	// and nil leaves the worker default (no cap).
	SourceMaxShare *float64 `bson:"source_max_share,omitempty" json:"source_max_share,omitempty"`
	// QueryRelevanceMin is omitted when unset, so runs without the gate keep the earlier snapshot shape.
	QueryRelevanceMin *float64            `bson:"query_relevance_min,omitempty" json:"query_relevance_min,omitempty"`
	Score             ScoreParameters     `bson:"score" json:"score"`
	Lifecycle         LifecycleParameters `bson:"lifecycle" json:"lifecycle"`
	// Detection is nil on runs created before v0.3; the worker then applies its starting values.
	Detection *DetectionParameters `bson:"detection,omitempty" json:"detection,omitempty"`
}
