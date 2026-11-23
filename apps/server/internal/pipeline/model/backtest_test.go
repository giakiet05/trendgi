package model

import (
	"errors"
	"testing"
	"time"
)

// TestValidateBacktest verifies the series rules and the run count.
func TestValidateBacktest(t *testing.T) {
	t.Parallel()
	now := time.Date(2026, 11, 23, 0, 0, 0, 0, time.UTC)
	from := now.Add(-48 * time.Hour)
	if err := ValidateBacktest("live-week-1", from, now, 6, now); err != nil {
		t.Fatalf("valid series rejected: %v", err)
	}
	for _, tc := range []struct {
		name     string
		from, to time.Time
		step     int64
		field    string
	}{
		{"Bad Name", from, now, 6, "name"},
		{"ok-name", from, now, 5, "step_hours"},
		{"ok-name", now, from, 6, "from"},
		{"ok-name", from, now.Add(time.Hour), 6, "to"},
		{"ok-name", now.Add(-60 * 24 * time.Hour), now, 6, "to"},
	} {
		var validation *ValidationError
		if err := ValidateBacktest(tc.name, tc.from, tc.to, tc.step, now); !errors.As(err, &validation) || validation.Field != tc.field {
			t.Fatalf("%+v: expected a %s error, got %v", tc, tc.field, err)
		}
	}
	series := BacktestSeries{From: from, To: now, StepHours: 6, RunIDs: []string{"a", "b"}, ActiveRunID: "b"}
	if series.Total() != 9 || series.Completed() != 1 {
		t.Fatalf("total %d completed %d", series.Total(), series.Completed())
	}
}
