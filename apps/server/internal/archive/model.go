// Package archive schedules and records archive and restore runs and serves them under
// `/api/v1/admin/archive` (plan v0.8 section 3.14, ADR-0031). The archiver service executes them.
package archive

import (
	"errors"
	"fmt"
	"slices"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/archivewire"
	"github.com/giakiet05/thesis/apps/server/internal/schedule"
)

// Run triggers.
const (
	TriggerSchedule = "SCHEDULE"
	TriggerManual   = "MANUAL"
	TriggerRestore  = "RESTORE"
)

// Run statuses: QUEUED until the archiver accepts the job, then the archiver's job status.
const (
	StatusQueued    = "QUEUED"
	StatusRunning   = archivewire.StatusRunning
	StatusSucceeded = archivewire.StatusSucceeded
	StatusFailed    = archivewire.StatusFailed
	StatusCancelled = archivewire.StatusCancelled
)

// RestoreConfirmation is the text a restore request must carry in `confirm`.
const RestoreConfirmation = "RESTORE"

// Run error codes.
const (
	ErrorArchiverUnavailable = "ARCHIVER_UNAVAILABLE"
	ErrorArchiverRejected    = "ARCHIVER_REJECTED"
	ErrorArchiverLost        = "ARCHIVER_LOST_JOB"
)

// Domain errors mapped to HTTP responses by the handler.
var (
	ErrRunNotFound         = errors.New("archive run not found")
	ErrRunActive           = errors.New("another archive run is active")
	ErrSlotTaken           = errors.New("archive slot already has a run")
	ErrRevisionConflict    = errors.New("archive settings changed concurrently")
	ErrConfirmation        = errors.New("restore needs confirm = RESTORE")
	ErrDatabaseUnavailable = errors.New("archive database unavailable")
	ErrArchiverUnavailable = errors.New("archiver unavailable")
	ErrArchiverBusy        = errors.New("archiver busy")
	ErrArchiverRejected    = errors.New("archiver rejected the job")
	ErrJobNotFound         = errors.New("archiver job not found")
)

// ValidationError reports an invalid request value.
type ValidationError struct {
	Field   string
	Message string
}

// Error returns "field: message".
func (e ValidationError) Error() string { return e.Field + ": " + e.Message }

// Settings is the single stored archive configuration.
type Settings struct {
	// DailyTime is the local "HH:MM" of the scheduled run, in Timezone.
	DailyTime string `json:"daily_time" bson:"daily_time"`
	Timezone  string `json:"timezone" bson:"timezone"`
	// Paused stops scheduled runs; manual runs and restores still work.
	Paused          bool      `json:"paused" bson:"paused"`
	RetentionDaily  int       `json:"retention_daily" bson:"retention_daily"`
	RetentionWeekly int       `json:"retention_weekly" bson:"retention_weekly"`
	MediaHotDays    int       `json:"media_hot_days" bson:"media_hot_days"`
	CleanupEnabled  bool      `json:"cleanup_enabled" bson:"cleanup_enabled"`
	Revision        int64     `json:"revision" bson:"revision"`
	UpdatedAt       time.Time `json:"updated_at" bson:"updated_at"`
}

// DefaultSettings seeds the stored settings: paused until the Drive remote is configured (rclone config),
// 7 daily + 4 weekly Mongo backups, media hot for 30 days, cleanup off (plan Q8).
func DefaultSettings() Settings {
	return Settings{DailyTime: "02:30", Timezone: "Asia/Ho_Chi_Minh", Paused: true, RetentionDaily: 7, RetentionWeekly: 4, MediaHotDays: 30}
}

// Wire returns the parameters snapshotted into a job.
func (s Settings) Wire() archivewire.Settings {
	return archivewire.Settings{RetentionDaily: s.RetentionDaily, RetentionWeekly: s.RetentionWeekly, MediaHotDays: s.MediaHotDays,
		CleanupEnabled: s.CleanupEnabled, Timezone: s.Timezone}
}

// Plan returns the daily schedule of the settings.
func (s Settings) Plan() (schedule.Plan, error) {
	return schedule.New(s.Timezone, s.DailyTime, 24*time.Hour)
}

// Validate checks the schedule and the archive parameters.
//
// Returns a ValidationError naming the first invalid field.
func (s Settings) Validate() error {
	if _, err := s.Plan(); err != nil {
		return ValidationError{Field: "daily_time", Message: err.Error()}
	}
	if err := s.Wire().Validate(); err != nil {
		return ValidationError{Field: "settings", Message: err.Error()}
	}
	return nil
}

// SettingsView adds the next scheduled run to the settings.
type SettingsView struct {
	Settings
	NextRunAt *time.Time `json:"next_run_at"`
}

// RunError explains why a run failed outside a step.
type RunError struct {
	Code    string `json:"code" bson:"code"`
	Message string `json:"message" bson:"message"`
}

// Run is one archive or restore run (collection `archive_runs`).
type Run struct {
	ID      string `json:"id" bson:"_id"`
	Trigger string `json:"trigger" bson:"trigger"`
	// ScheduledFor is the slot a scheduled run belongs to; unique, so one slot never runs twice.
	ScheduledFor *time.Time                 `json:"scheduled_for,omitempty" bson:"scheduled_for,omitempty"`
	Steps        []archivewire.StepType     `json:"steps" bson:"steps"`
	Settings     archivewire.Settings       `json:"settings" bson:"settings"`
	Restore      *archivewire.RestoreParams `json:"restore,omitempty" bson:"restore,omitempty"`
	Status       string                     `json:"status" bson:"status"`
	StepStates   []archivewire.StepState    `json:"step_states" bson:"step_states"`
	// Lock is "archive" while the run is active; a unique partial index allows one active run.
	Lock            string     `json:"-" bson:"lock,omitempty"`
	CancelRequested bool       `json:"cancel_requested" bson:"cancel_requested"`
	CancelDelivered bool       `json:"-" bson:"cancel_delivered"`
	Error           *RunError  `json:"error" bson:"error"`
	CreatedAt       time.Time  `json:"created_at" bson:"created_at"`
	StartedAt       *time.Time `json:"started_at" bson:"started_at"`
	FinishedAt      *time.Time `json:"finished_at" bson:"finished_at"`
	// LastContactAt is the last time the archiver answered about this run.
	LastContactAt *time.Time `json:"-" bson:"last_contact_at"`
	UpdatedAt     time.Time  `json:"updated_at" bson:"updated_at"`
}

// lockValue marks the active run.
const lockValue = "archive"

// Active reports whether the run may still change.
func (r Run) Active() bool { return r.Status == StatusQueued || r.Status == StatusRunning }

// Command returns the job command for the archiver; it is deterministic, so a resend is an idempotent replay.
func (r Run) Command() archivewire.Command {
	return archivewire.Command{CommandID: r.ID, Steps: r.Steps, Settings: r.Settings, Restore: r.Restore}
}

// RestoreRequest is the body of a restore.
type RestoreRequest struct {
	// Mongo restores the named backup when set.
	Backup string `json:"backup"`
	// Media restores media objects, optionally only those modified in [From, To).
	Media   bool       `json:"media"`
	From    *time.Time `json:"from"`
	To      *time.Time `json:"to"`
	Confirm string     `json:"confirm"`
}

// Steps validates the request and returns the restore steps.
//
// Errors: ErrConfirmation without the confirmation text; ValidationError for an empty or invalid selection.
func (r RestoreRequest) Steps() ([]archivewire.StepType, error) {
	if r.Confirm != RestoreConfirmation {
		return nil, ErrConfirmation
	}
	var steps []archivewire.StepType
	if r.Backup != "" {
		if _, _, ok := archivewire.ParseBackupName(r.Backup); !ok {
			return nil, ValidationError{Field: "backup", Message: "is not a backup file name"}
		}
		steps = append(steps, archivewire.StepRestoreMongo)
	}
	if r.Media {
		steps = append(steps, archivewire.StepRestoreMedia)
	} else if r.From != nil || r.To != nil {
		return nil, ValidationError{Field: "media", Message: "a date range needs media = true"}
	}
	if len(steps) == 0 {
		return nil, ValidationError{Field: "backup", Message: "choose a backup, media, or both"}
	}
	if r.From != nil && r.To != nil && !r.From.Before(*r.To) {
		return nil, ValidationError{Field: "from", Message: "must be before to"}
	}
	return steps, nil
}

// ValidateBackupSteps checks a manual run's step list.
//
// Errors: ValidationError for an empty list, unknown or restore steps.
func ValidateBackupSteps(steps []archivewire.StepType) ([]archivewire.StepType, error) {
	if len(steps) == 0 {
		return nil, ValidationError{Field: "steps", Message: "choose at least one step"}
	}
	ordered := make([]archivewire.StepType, 0, len(steps))
	for _, step := range archivewire.BackupSteps {
		if slices.Contains(steps, step) {
			ordered = append(ordered, step)
		}
	}
	if len(ordered) != len(steps) {
		return nil, ValidationError{Field: "steps", Message: fmt.Sprintf("must be distinct values of %v", archivewire.BackupSteps)}
	}
	return ordered, nil
}

// StorageView is the storage history of the chart, oldest first.
type StorageView struct {
	Items []archivewire.StorageStats `json:"items"`
}
