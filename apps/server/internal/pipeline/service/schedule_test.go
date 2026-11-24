package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// memorySchedule is an in-memory ScheduleStore with compare-and-set.
type memorySchedule struct{ current *model.IngestSchedule }

func (m *memorySchedule) Current(_ context.Context, defaults model.IngestSchedule, now time.Time) (model.IngestSchedule, error) {
	if m.current == nil {
		seed := defaults
		seed.Revision, seed.UpdatedAt = 1, now
		m.current = &seed
	}
	return *m.current, nil
}

func (m *memorySchedule) Update(_ context.Context, expected int64, next model.IngestSchedule) error {
	if m.current.Revision != expected {
		return model.ErrScheduleRevisionConflict
	}
	m.current = &next
	return nil
}

// newScheduleHarness wires a stored schedule seeded from defaults; the clock starts at 08:00 UTC (15:00 in Ho Chi Minh City).
func newScheduleHarness(t *testing.T, defaults model.IngestSchedule) (*harness, *memorySchedule) {
	t.Helper()
	h := newHarness(t)
	store := &memorySchedule{}
	h.service.options.Schedule, h.service.options.IngestDefaults = store, defaults
	return h, store
}

var everySixHours = model.IngestSchedule{Enabled: true, AnchorTime: "01:00", IntervalMinutes: 360, Timezone: "Asia/Ho_Chi_Minh"}

// TestScheduleViewAndUpdate seeds from the environment, reports the next run, validates and compares revisions.
func TestScheduleViewAndUpdate(t *testing.T) {
	ctx := context.Background()
	h, _ := newScheduleHarness(t, everySixHours)
	h.now = time.Date(2026, 11, 12, 7, 0, 0, 0, time.UTC) // 14:00 local; seeded now, so the 13:00 slot is skipped
	view, err := h.service.GetSchedule(ctx)
	want := time.Date(2026, 11, 12, 12, 0, 0, 0, time.UTC) // 19:00 local
	if err != nil || view.Revision != 1 || view.NextRunAt == nil || !view.NextRunAt.Equal(want) {
		t.Fatalf("view = %+v %v, want next %v", view, err, want)
	}
	off := everySixHours
	off.Enabled = false
	view, err = h.service.UpdateSchedule(ctx, 1, off)
	if err != nil || view.Revision != 2 || view.Enabled || view.NextRunAt != nil {
		t.Fatalf("disable = %+v %v", view, err)
	}
	if again, err := h.service.UpdateSchedule(ctx, 2, off); err != nil || again.Revision != 2 {
		t.Fatalf("unchanged update made a revision: %+v %v", again, err)
	}
	if _, err := h.service.UpdateSchedule(ctx, 1, everySixHours); !errors.Is(err, model.ErrScheduleRevisionConflict) {
		t.Fatalf("stale revision = %v", err)
	}
	var validation *model.ValidationError
	for field, bad := range map[string]model.IngestSchedule{
		"anchor_time":      {Enabled: true, AnchorTime: "1am", IntervalMinutes: 360, Timezone: "Asia/Ho_Chi_Minh"},
		"interval_minutes": {Enabled: true, AnchorTime: "01:00", IntervalMinutes: 0, Timezone: "Asia/Ho_Chi_Minh"},
		"timezone":         {Enabled: true, AnchorTime: "01:00", IntervalMinutes: 360, Timezone: "Mars/Base"},
	} {
		if _, err := h.service.UpdateSchedule(ctx, 2, bad); !errors.As(err, &validation) || validation.Field != field {
			t.Fatalf("%s: err = %v", field, err)
		}
	}
}

// TestSchedulerFollowsTheStoredSchedule starts runs only while enabled and never for a slot due before the last change.
func TestSchedulerFollowsTheStoredSchedule(t *testing.T) {
	ctx := context.Background()
	h, store := newScheduleHarness(t, everySixHours)
	var waiting time.Time
	count := func() int { return len(h.store.runs) }

	h.now = time.Date(2026, 11, 12, 6, 30, 0, 0, time.UTC) // 13:30 local: seeded now, the 13:00 slot is older
	h.service.checkIngestSchedule(ctx, &waiting)
	if count() != 0 {
		t.Fatalf("a slot due before the schedule was stored started a run")
	}
	h.now = time.Date(2026, 11, 12, 12, 1, 0, 0, time.UTC) // 19:01 local
	h.service.checkIngestSchedule(ctx, &waiting)
	if count() != 1 {
		t.Fatalf("runs after the 19:00 slot = %d, want 1", count())
	}
	for id, run := range h.store.runs {
		run.Status = model.RunCompleted
		h.store.runs[id] = run
	}
	off := *store.current
	off.Enabled = false
	if _, err := h.service.UpdateSchedule(ctx, off.Revision, off); err != nil {
		t.Fatal(err)
	}
	h.now = time.Date(2026, 11, 12, 18, 1, 0, 0, time.UTC) // 01:01 next day
	h.service.checkIngestSchedule(ctx, &waiting)
	if count() != 1 {
		t.Fatalf("a disabled schedule started a run")
	}
	on := *store.current
	on.Enabled = true
	if _, err := h.service.UpdateSchedule(ctx, on.Revision, on); err != nil {
		t.Fatal(err)
	}
	h.service.checkIngestSchedule(ctx, &waiting)
	if count() != 1 {
		t.Fatalf("enabling started the 01:00 slot that was due before the change")
	}
	h.now = time.Date(2026, 11, 13, 0, 1, 0, 0, time.UTC) // 07:01 local
	h.service.checkIngestSchedule(ctx, &waiting)
	if count() != 2 {
		t.Fatalf("runs after re-enabling = %d, want 2", count())
	}
}
