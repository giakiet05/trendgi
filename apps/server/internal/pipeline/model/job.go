package model

import (
	"encoding/json"
	"time"
)

// JobState is the worker-side execution state of one job.
type JobState string

// Worker job states.
const (
	JobQueued          JobState = "QUEUED"
	JobRunning         JobState = "RUNNING"
	JobCancelRequested JobState = "CANCEL_REQUESTED"
	JobCancelled       JobState = "CANCELLED"
	JobCompleted       JobState = "COMPLETED"
	JobFailed          JobState = "FAILED"
)

// StepStatus maps a worker state to the step status vocabulary.
func (s JobState) StepStatus() (StepStatus, bool) {
	switch s {
	case JobQueued:
		return StepQueued, true
	case JobRunning:
		return StepRunning, true
	case JobCancelRequested:
		return StepCancelRequested, true
	case JobCancelled:
		return StepCancelled, true
	case JobCompleted:
		return StepCompleted, true
	case JobFailed:
		return StepFailed, true
	}
	return "", false
}

// JobInput is the step input sent to the worker; the Backend derives it from run state.
type JobInput struct {
	Kind Kind `json:"kind"`
	// Nil fields encode as null (absent for the worker); an empty slice encodes as [] (present).
	PreviousOffsets []Offset       `json:"previous_offsets"`
	Offsets         []Offset       `json:"offsets"`
	Criteria        *CriteriaInput `json:"criteria"`
	// EvaluatedAt (RFC 3339) and Parameters feed SEAL_INPUT of EVALUATE runs and every Processing step.
	EvaluatedAt *string               `json:"evaluated_at"`
	Parameters  *ProcessingParameters `json:"parameters"`
	// SourceLastSuccess (RFC 3339 per source) goes to SEAL_INPUT, DETECT_TRENDS and UPDATE_TRENDS of INGEST runs.
	SourceLastSuccess map[string]string `json:"source_last_success,omitempty"`
}

// CriteriaInput is the wire form of Criteria (RFC 3339 timestamps, explicit null sources).
type CriteriaInput struct {
	Sources       []string `json:"sources"`
	LastSeenFrom  string   `json:"last_seen_from"`
	LastSeenUntil string   `json:"last_seen_until"`
}

// JobCommand is one immutable dispatch.
type JobCommand struct {
	JobID         string          `json:"job_id"`
	RunID         string          `json:"run_id"`
	Step          StepName        `json:"step"`
	AttemptNumber int64           `json:"attempt_number"`
	Input         json.RawMessage `json:"input"`
}

// JobResult carries counters, step output and peak resident memory of a completed job.
type JobResult struct {
	Counts               map[string]int64 `json:"counts"`
	Output               JobOutput        `json:"output"`
	PreprocessingVersion string           `json:"preprocessing_version"`
	PeakRSSMB            *int64           `json:"peak_rss_mb,omitempty"`
}

// JobOutput is the step output the Backend persists in Sealed (only SEAL_INPUT fields are read).
type JobOutput struct {
	Offsets     []Offset       `json:"offsets"`
	Criteria    *CriteriaInput `json:"criteria"`
	EvaluatedAt *string        `json:"evaluated_at"`
	// SourceLastSuccess echoes the crawl times the run was sealed with.
	SourceLastSuccess map[string]time.Time `json:"source_last_success"`
}

// LanguageModels names the provider and model of each LLM call of the worker; a backtest series pins them.
type LanguageModels struct {
	DecisionProvider string `bson:"decision_provider" json:"decision_provider"`
	DecisionModel    string `bson:"decision_model" json:"decision_model"`
	ResponseProvider string `bson:"response_provider" json:"response_provider"`
	ResponseModel    string `bson:"response_model" json:"response_model"`
}

// JobSnapshot is the worker's authoritative in-memory status of one job.
type JobSnapshot struct {
	JobID            string           `json:"job_id"`
	RunID            string           `json:"run_id"`
	Step             StepName         `json:"step"`
	AttemptNumber    int64            `json:"attempt_number"`
	State            JobState         `json:"state"`
	AcceptedAt       time.Time        `json:"accepted_at"`
	StartedAt        *time.Time       `json:"started_at"`
	FinishedAt       *time.Time       `json:"finished_at"`
	Progress         map[string]int64 `json:"progress"`
	Result           *JobResult       `json:"result"`
	Error            *RunError        `json:"error"`
	SnapshotRevision int64            `json:"snapshot_revision"`
	ControlRevision  int64            `json:"control_revision"`
}

// ValidFor reports whether a snapshot belongs to the attempt and is internally consistent.
func (s JobSnapshot) ValidFor(attempt Attempt, runID string, step StepName) bool {
	if s.JobID != attempt.JobID || s.RunID != runID || s.Step != step || s.AttemptNumber != attempt.Number || s.SnapshotRevision < 1 {
		return false
	}
	if _, ok := s.State.StepStatus(); !ok {
		return false
	}
	if s.State == JobCompleted && s.Result == nil {
		return false
	}
	if s.State == JobFailed && s.Error == nil {
		return false
	}
	for _, counts := range []map[string]int64{s.Progress, resultCounts(s.Result)} {
		for _, value := range counts {
			if value < 0 {
				return false
			}
		}
	}
	return true
}

// resultCounts returns result counters or nil.
func resultCounts(result *JobResult) map[string]int64 {
	if result == nil {
		return nil
	}
	return result.Counts
}
