package model

import (
	"errors"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/schedule"
)

// ErrScheduleRevisionConflict reports an ingest schedule update based on a stale revision.
var ErrScheduleRevisionConflict = errors.New("ingest schedule revision conflict")

// IngestSchedule is the stored plan of automatic INGEST runs (v0.6 round 0, U6).
//
// It is seeded from PIPELINE_INGEST_* on first read; afterwards the dashboard edits it and the
// scheduler reads it on every check, so changes apply without a restart.
type IngestSchedule struct {
	Revision        int64     `bson:"revision" json:"revision"`
	Enabled         bool      `bson:"enabled" json:"enabled"`
	AnchorTime      string    `bson:"anchor_time" json:"anchor_time"`
	IntervalMinutes int       `bson:"interval_minutes" json:"interval_minutes"`
	Timezone        string    `bson:"timezone" json:"timezone"`
	UpdatedAt       time.Time `bson:"updated_at" json:"updated_at"`
}

// IngestScheduleView is the schedule with its next due time; NextRunAt is nil while it is disabled.
type IngestScheduleView struct {
	IngestSchedule
	NextRunAt *time.Time `json:"next_run_at"`
}

// Plan validates the schedule and returns its computable form.
//
// Returns a ValidationError naming the invalid field (anchor_time, interval_minutes or timezone).
func (s IngestSchedule) Plan() (schedule.Plan, error) {
	if s.IntervalMinutes < 1 || s.IntervalMinutes > 24*60 {
		return schedule.Plan{}, &ValidationError{Field: "interval_minutes", Message: "must be between 1 and 1440"}
	}
	plan, err := schedule.New(s.Timezone, s.AnchorTime, time.Duration(s.IntervalMinutes)*time.Minute)
	if err != nil {
		field := "timezone"
		if strings.HasPrefix(err.Error(), "anchor") {
			field = "anchor_time"
		}
		return schedule.Plan{}, &ValidationError{Field: field, Message: err.Error()}
	}
	return plan, nil
}
