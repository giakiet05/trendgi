package model

import (
	"testing"
	"time"
)

// TestWorkedTime counts only the time attempts ran, across failures, retries and pauses.
func TestWorkedTime(t *testing.T) {
	t.Parallel()
	start := time.Date(2026, 12, 29, 5, 0, 0, 0, time.UTC)
	minute := func(value int) *time.Time { at := start.Add(time.Duration(value) * time.Minute); return &at }
	attempt := func(status StepStatus, from, to *time.Time) Attempt {
		return Attempt{Status: status, StartedAt: from, FinishedAt: to}
	}
	done := Step{Attempts: []Attempt{attempt(StepCompleted, minute(0), minute(10))}}
	failed := attempt(StepFailed, minute(12), minute(15))
	for name, test := range map[string]struct {
		steps   []Step
		minutes int64
		since   *time.Time
	}{
		"nothing started":            {steps: []Step{{}, {Attempts: []Attempt{attempt(StepQueued, nil, nil)}}}},
		"paused after a step":        {steps: []Step{done, {}}, minutes: 10},
		"stopped by a failure":       {steps: []Step{done, {Attempts: []Attempt{failed}}}, minutes: 13},
		"retried three hours later":  {steps: []Step{done, {Attempts: []Attempt{failed, attempt(StepCompleted, minute(195), minute(200))}}}, minutes: 18},
		"running":                    {steps: []Step{done, {Attempts: []Attempt{failed, attempt(StepRunning, minute(195), nil)}}}, minutes: 13, since: minute(195)},
		"running, then asked to end": {steps: []Step{{Attempts: []Attempt{attempt(StepCancelRequested, minute(1), nil)}}}, since: minute(1)},
		"ended at an unknown time":   {steps: []Step{done, {Attempts: []Attempt{attempt(StepUnknown, minute(12), nil)}}}, minutes: 10},
	} {
		got := WorkedTime(test.steps)
		if got.MS != test.minutes*60_000 || (got.Since == nil) != (test.since == nil) || got.Since != nil && !got.Since.Equal(*test.since) {
			t.Errorf("%s: %+v", name, got)
		}
	}
	total := Worked{MS: 5}.Plus(Worked{MS: 7, Since: minute(1)}).Plus(Worked{MS: 1})
	if total.MS != 13 || total.Since == nil || !total.Since.Equal(*minute(1)) {
		t.Errorf("sum = %+v", total)
	}
}
