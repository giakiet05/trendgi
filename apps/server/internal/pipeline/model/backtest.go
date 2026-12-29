package model

import (
	"errors"
	"regexp"
	"time"
)

// Backtest series statuses (ADR-0020).
const (
	// BacktestRunning creates the series' EVALUATE runs one after another.
	BacktestRunning = "RUNNING"
	// BacktestPaused lets the current run finish and starts no new one.
	BacktestPaused = "PAUSED"
	// BacktestCompleted evaluated every time of the series.
	BacktestCompleted = "COMPLETED"
	// BacktestFailed stopped because one of its runs did not complete.
	BacktestFailed = "FAILED"
	// BacktestCancelled was stopped by a user.
	BacktestCancelled = "CANCELLED"
)

// TriggerBacktest marks EVALUATE runs created by a backtest series.
const TriggerBacktest = "BACKTEST"

// MaxBacktestRuns bounds one series (200 runs is 50 days every 6 hours).
const MaxBacktestRuns = 200

var (
	// ErrBacktestNotFound identifies a missing backtest series.
	ErrBacktestNotFound = errors.New("backtest series not found")
	// ErrBacktestNameTaken rejects a series name already used; the name is the topic namespace.
	ErrBacktestNameTaken = errors.New("backtest series name is already used")
	// ErrBacktestControlConflict rejects a control that does not apply to the series' status.
	ErrBacktestControlConflict = errors.New("backtest series status does not allow this control")

	backtestName = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{2,39}$`)
)

// BacktestSeries evaluates past times T = From, From+Step, ..., up to To as EVALUATE runs in its own topic
// namespace, so its topics and trends never mix with live ones.
type BacktestSeries struct {
	ID          string     `bson:"_id" json:"id"`
	Name        string     `bson:"name" json:"name"`
	From        time.Time  `bson:"from" json:"from"`
	To          time.Time  `bson:"to" json:"to"`
	StepHours   int64      `bson:"step_hours" json:"step_hours"`
	Status      string     `bson:"status" json:"status"`
	NextAt      *time.Time `bson:"next_at" json:"next_at"`
	RunIDs      []string   `bson:"run_ids" json:"run_ids"`
	ActiveRunID string     `bson:"active_run_id" json:"active_run_id"`
	Error       string     `bson:"error" json:"error"`
	// ParameterOverrides are the requested flat config overrides, retained for compatibility and inspection.
	ParameterOverrides map[string]any `bson:"parameter_overrides,omitempty" json:"parameter_overrides,omitempty"`
	// Parameters is the full effective snapshot pinned at creation; nil identifies a legacy series to pin before its next run.
	Parameters *ProcessingParameters `bson:"parameters,omitempty" json:"parameters,omitempty"`
	// ConfigRevision and Overrides record the live configuration revision and the differences applied once to it.
	ConfigRevision int64          `bson:"config_revision,omitempty" json:"config_revision"`
	Overrides      []ConfigChange `bson:"overrides,omitempty" json:"overrides"`
	// Models are the language models of the worker when the series was created; nil when it runs without the LLM.
	// The series pauses rather than continue with another model, so all its runs stay comparable.
	Models     *LanguageModels `bson:"models,omitempty" json:"models"`
	CreatedAt  time.Time       `bson:"created_at" json:"created_at"`
	UpdatedAt  time.Time       `bson:"updated_at" json:"updated_at"`
	FinishedAt *time.Time      `bson:"finished_at" json:"finished_at"`
	Revision   int64           `bson:"revision" json:"-"`
	// Worked sums the running time of the series' runs; it is read with the series and never stored.
	Worked `bson:"-"`
}

// Total returns how many evaluation times the series has.
func (b BacktestSeries) Total() int64 {
	return int64(b.To.Sub(b.From)/(time.Duration(b.StepHours)*time.Hour)) + 1
}

// Completed returns how many of the series' runs finished, i.e. created runs except the active one.
func (b BacktestSeries) Completed() int64 {
	completed := int64(len(b.RunIDs))
	if b.ActiveRunID != "" {
		completed--
	}
	return completed
}

// IsOpen reports whether the series may still create runs.
func (b BacktestSeries) IsOpen() bool {
	return b.Status == BacktestRunning || b.Status == BacktestPaused
}

// ValidateBacktest checks a new series.
//
// Parameters:
//   - name: lowercase letters, digits and dashes, 3-40 characters; used as the topic namespace.
//   - from, to: first and last evaluation time; from < to <= now.
//   - stepHours: hours between evaluations; must divide 24.
//   - now: current time.
//
// Returns a ValidationError for the first invalid field, nil otherwise.
func ValidateBacktest(name string, from, to time.Time, stepHours int64, now time.Time) error {
	switch {
	case !backtestName.MatchString(name):
		return NewValidationError("name", "must be 3-40 lowercase letters, digits or dashes, starting with a letter or digit")
	case stepHours <= 0 || 24%stepHours != 0:
		return NewValidationError("step_hours", "must divide 24 (1, 2, 3, 4, 6, 8, 12 or 24)")
	case !from.Before(to):
		return NewValidationError("from", "must be earlier than to")
	case to.After(now):
		return NewValidationError("to", "must not be in the future")
	}
	series := BacktestSeries{From: from, To: to, StepHours: stepHours}
	if series.Total() > MaxBacktestRuns {
		return NewValidationError("to", "the series must have at most 200 evaluation times")
	}
	return nil
}
