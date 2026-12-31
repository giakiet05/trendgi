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
	// StepReviewTopics takes down topics that left their own matter and merges topics that are one story.
	StepReviewTopics  StepName = "REVIEW_TOPICS"
	StepAnalyzeTopics StepName = "ANALYZE_TOPICS"
	// StepDetectTrends opens trends; StepUpdateTrends follows and closes them and writes the numbers of every topic.
	StepDetectTrends StepName = "DETECT_TRENDS"
	StepUpdateTrends StepName = "UPDATE_TRENDS"
)

// processingSteps is the ordered Processing stage of every pipeline kind.
var processingSteps = []StepName{
	StepSelectDocuments, StepEmbedDocuments, StepFilterOffQuery, StepClusterDocuments,
	StepMatchTopics, StepReviewTopics, StepAnalyzeTopics, StepDetectTrends, StepUpdateTrends,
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
	// SourceLastSuccess is the last successful crawl per source when an INGEST run was sealed; nil (evaluations of
	// the past, older runs) makes the worker treat every source as alive.
	SourceLastSuccess map[string]time.Time `bson:"source_last_success,omitempty"`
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
	PeakRSSMB        *int64           `bson:"peak_rss_mb,omitempty"`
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
	// Pinned keeps the run's documents, clusters and map past the retention period.
	Pinned bool `bson:"pinned,omitempty"`
	// DetailsExpiredAt is when that detail was deleted; the run itself, its counters and its topics' numbers stay.
	DetailsExpiredAt *time.Time `bson:"details_expired_at,omitempty"`
	// AutoRetries counts how many times the server automatically retried an interrupted step after JOB_LOST.
	AutoRetries int64 `bson:"auto_retries,omitempty"`
	// AutoRetriedStep records the last step automatically retried after JOB_LOST.
	AutoRetriedStep StepName `bson:"auto_retried_step,omitempty"`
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
