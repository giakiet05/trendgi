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
)

// IsValid reports whether the kind is defined.
func (k Kind) IsValid() bool { return k == KindIngest || k == KindReprocess }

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

// Steps implemented by the Processor worker.
const (
	StepSealInput      StepName = "SEAL_INPUT"
	StepIngest         StepName = "INGEST"
	StepBuildDocuments StepName = "BUILD_DOCUMENTS"
)

// StageDefinition lists the ordered steps of one stage; Processing has none yet.
type StageDefinition struct {
	Stage Stage
	Steps []StepName
}

// Definition returns the ordered stages of a pipeline kind. Adding a Processing
// step only requires extending this table and a worker handler.
func Definition(kind Kind) []StageDefinition {
	preprocessing := []StepName{StepSealInput, StepIngest, StepBuildDocuments}
	if kind == KindReprocess {
		preprocessing = []StepName{StepSealInput, StepBuildDocuments}
	}
	return []StageDefinition{{Stage: StagePreprocessing, Steps: preprocessing}, {Stage: StageProcessing, Steps: nil}}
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
	ID                   string     `bson:"_id"`
	CommandID            string     `bson:"command_id"`
	Lock                 string     `bson:"lock"`
	Kind                 Kind       `bson:"kind"`
	Trigger              string     `bson:"trigger"`
	Status               RunStatus  `bson:"status"`
	Criteria             *Criteria  `bson:"criteria"`
	Sealed               *Sealed    `bson:"sealed"`
	PreprocessingVersion string     `bson:"preprocessing_version"`
	Steps                []Step     `bson:"steps"`
	ControlRevision      int64      `bson:"control_revision"`
	ControlAction        string     `bson:"control_action"`
	ControlRequestedAt   *time.Time `bson:"control_requested_at"`
	Error                *RunError  `bson:"error"`
	RequestedAt          time.Time  `bson:"requested_at"`
	StartedAt            *time.Time `bson:"started_at"`
	FinishedAt           *time.Time `bson:"finished_at"`
	UpdatedAt            time.Time  `bson:"updated_at"`
	Revision             int64      `bson:"revision"`
}

// LockValue is the constant every run stores so a partial unique index admits one active run.
const LockValue = "pipeline"

// NewRun builds a QUEUED run with every defined step PENDING.
func NewRun(id, commandID string, kind Kind, criteria *Criteria, now time.Time) PipelineRun {
	steps := []Step{}
	for _, stage := range Definition(kind) {
		for _, name := range stage.Steps {
			steps = append(steps, Step{Name: name, Stage: stage.Stage, Status: StepPending, Attempts: []Attempt{}})
		}
	}
	return PipelineRun{ID: id, CommandID: commandID, Lock: LockValue, Kind: kind, Trigger: "MANUAL", Status: RunQueued,
		Criteria: criteria, Steps: steps, RequestedAt: now, UpdatedAt: now, Revision: 1}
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

// SameCommand reports whether a replayed create request matches this run's intent.
func (r *PipelineRun) SameCommand(kind Kind, criteria *Criteria) bool {
	if r.Kind != kind || (r.Criteria == nil) != (criteria == nil) {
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
		return NewValidationError("filter[kind]", "must be INGEST or REPROCESS")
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
