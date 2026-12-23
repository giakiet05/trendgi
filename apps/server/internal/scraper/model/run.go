package model

import (
	"math"
	"time"
)

// RunStatus identifies execution state independently of observed source health.
type RunStatus string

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

// IsActive reports whether the run still needs scraper reconciliation.
func (s RunStatus) IsActive() bool {
	return s == RunQueued || s == RunRunning || s == RunPauseRequested || s == RunPaused || s == RunResumeRequested || s == RunCancelRequested
}

// IsValid reports whether the status belongs to the public run contract.
func (s RunStatus) IsValid() bool {
	return s.IsActive() || s == RunCompleted || s == RunFailed || s == RunUnknown || s == RunCancelled
}

// RunTrigger identifies the origin of a run request.
type RunTrigger string

const (
	TriggerManual    RunTrigger = "MANUAL"
	TriggerScheduled RunTrigger = "SCHEDULED"
)

// RunTargetScope selects the active target groups frozen into a command.
type RunTargetScope string

const (
	RunTargetsAll      RunTargetScope = "ALL"
	RunTargetsSeeds    RunTargetScope = "SEEDS"
	RunTargetsKeywords RunTargetScope = "KEYWORDS"
)

// Effective maps legacy runs without a scope to the original all-target behavior.
func (s RunTargetScope) Effective() RunTargetScope {
	if s == "" {
		return RunTargetsAll
	}
	return s
}

// PollTarget holds a complete backend-owned seed or keyword definition.
type PollTarget struct {
	Kind          string             `bson:"kind"`
	TargetKey     string             `bson:"target_key,omitempty"`
	DisplayName   string             `bson:"display_name,omitempty"`
	ChannelConfig *SeedChannelConfig `bson:"channel_config,omitempty"`
	Query         string             `bson:"query,omitempty"`
}

// PollInput freezes the control payload for identical retries after config changes.
type PollInput struct {
	Targets []PollTarget      `bson:"targets"`
	Options *RuntimeOverrides `bson:"options"`
}

// MediaCounts reports observed archival references; nil preserves unknown legacy values.
type MediaCounts struct {
	MediaDiscovered      *int64 `bson:"media_discovered" json:"media_discovered"`
	MediaStored          *int64 `bson:"media_stored" json:"media_stored"`
	MediaFailed          *int64 `bson:"media_failed" json:"media_failed"`
	MediaBytesStored     *int64 `bson:"media_bytes_stored" json:"media_bytes_stored"`
	ItemsMediaIncomplete *int64 `bson:"items_media_incomplete" json:"items_media_incomplete"`
}

// RunCounts exposes aggregate counters without retaining scraped content.
type RunCounts struct {
	TargetsRequested int64 `bson:"targets_requested" json:"targets_requested"`
	TargetsFailed    int64 `bson:"targets_failed" json:"targets_failed"`
	ItemsPublished   int64 `bson:"items_published" json:"items_published"`
	MediaCounts      `bson:",inline"`
}

// RunError is a bounded safe summary for a terminal run.
type RunError struct {
	Code    string `bson:"code" json:"code"`
	Message string `bson:"message" json:"message"`
}

// ScraperRun stores execution metadata and an internal immutable command snapshot.
type ScraperRun struct {
	ControlRevision             int64      `bson:"control_revision"`
	ControlAction               string     `bson:"control_action"`
	ControlRequestedAt          *time.Time `bson:"control_requested_at"`
	AcknowledgedControlRevision int64      `bson:"acknowledged_control_revision"`
	SnapshotRevision            int64      `bson:"snapshot_revision"`
	ID                          string     `bson:"_id"`
	CommandID                   string     `bson:"command_id"`
	ScraperPollID               *string    `bson:"scraper_poll_id"`
	Source                      Source     `bson:"source"`
	Trigger                     RunTrigger `bson:"trigger"`
	// ScheduledFor is the schedule slot a SCHEDULED run serves; nil for manual runs.
	ScheduledFor     *time.Time     `bson:"scheduled_for,omitempty"`
	TargetScope      RunTargetScope `bson:"target_scope"`
	Status           RunStatus      `bson:"status"`
	HealthStatus     *string        `bson:"health_status"`
	ConfigRevision   int64          `bson:"config_revision"`
	RequestedAt      time.Time      `bson:"requested_at"`
	StartedAt        *time.Time     `bson:"started_at"`
	FinishedAt       *time.Time     `bson:"finished_at"`
	PausedAt         *time.Time     `bson:"paused_at,omitempty"`
	PausedDurationMs int64          `bson:"paused_duration_ms,omitempty"`
	Counts           RunCounts      `bson:"counts"`
	Error            *RunError      `bson:"error"`
	Input            PollInput      `bson:"input"`
	Revision         int64          `bson:"revision"`
	UpdatedAt        time.Time      `bson:"updated_at"`
}

// RunListOptions defines the closed filter, sort, and pagination contract.
type RunListOptions struct {
	Source     *Source
	Statuses   []RunStatus
	Trigger    *RunTrigger
	PageNumber int64
	PageSize   int64
	Sort       string
	Descending bool
}

// RunPage holds a source-filtered page and its matching count.
type RunPage struct {
	Items      []ScraperRun
	TotalItems int64
}

// ValidateRunListOptions rejects unsupported filters and unsafe pagination offsets.
func ValidateRunListOptions(o RunListOptions) error {
	if o.Source != nil && !o.Source.IsValid() {
		return NewValidationError("filter[source]", "must identify a supported source")
	}
	for _, status := range o.Statuses {
		if !status.IsValid() {
			return NewValidationError("filter[status]", "contains an unsupported status")
		}
	}
	if o.Trigger != nil && *o.Trigger != TriggerManual && *o.Trigger != TriggerScheduled {
		return NewValidationError("filter[trigger]", "must be MANUAL or SCHEDULED")
	}
	if o.PageNumber < 1 {
		return NewValidationError("page[number]", "must be greater than zero")
	}
	if o.PageSize < 1 || o.PageSize > 100 {
		return NewValidationError("page[size]", "must be between 1 and 100")
	}
	if o.PageNumber-1 > math.MaxInt64/o.PageSize {
		return NewValidationError("page[number]", "is too large")
	}
	switch o.Sort {
	case "requested_at", "started_at", "finished_at", "status":
		return nil
	default:
		return NewValidationError("sort", "must be requested_at, started_at, finished_at, or status")
	}
}

// PollResult contains the terminal counters reported by a private scraper.
type PollResult struct {
	HealthStatus string `json:"health_status"`
	RunCounts
}

// PollProgress carries live counters independently of terminal collection health.
type PollProgress struct {
	ItemsPublished int64 `json:"items_published"`
	MediaCounts
}

// PollSnapshot represents the private API status rather than a public resource.
type PollSnapshot struct {
	SnapshotRevision int64         `json:"snapshot_revision"`
	ControlRevision  int64         `json:"control_revision"`
	PollID           string        `json:"poll_id"`
	CommandID        string        `json:"command_id"`
	Source           Source        `json:"source"`
	State            RunStatus     `json:"state"`
	AcceptedAt       time.Time     `json:"accepted_at"`
	StartedAt        *time.Time    `json:"started_at"`
	FinishedAt       *time.Time    `json:"finished_at"`
	Result           *PollResult   `json:"result"`
	Error            *RunError     `json:"error"`
	Progress         *PollProgress `json:"progress"`
}

// PollRejection identifies a confirmed refusal before scraper command acceptance.
type PollRejection struct{ Code string }

// Error returns a safe rejection description without remote response details.
func (e *PollRejection) Error() string { return "scraper rejected command: " + e.Code }

// Unwrap exposes the stable unavailable classification to callers.
func (e *PollRejection) Unwrap() error { return ErrScraperUnavailable }

// ActiveRunStatuses returns every state that retains the source execution slot.
func ActiveRunStatuses() []RunStatus {
	return []RunStatus{RunQueued, RunRunning, RunPauseRequested, RunPaused, RunResumeRequested, RunCancelRequested}
}

// ControlTransition validates a user action without modifying the confirmed outcome.
func ControlTransition(status RunStatus, action string) (RunStatus, error) {
	switch action {
	case "pause":
		if status == RunRunning {
			return RunPauseRequested, nil
		}
	case "resume":
		if status == RunPaused {
			return RunResumeRequested, nil
		}
	case "cancel":
		if status.IsActive() && status != RunCancelRequested {
			return RunCancelRequested, nil
		}
	}
	return status, ErrControlConflict
}
