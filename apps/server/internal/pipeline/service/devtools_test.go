package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// fakeDevTools records resets and answers a fixed re-cluster window.
type fakeDevTools struct {
	resets  []model.AnalyticsReset
	preview model.ReclusterPreview
	asked   *time.Time
}

func (f *fakeDevTools) ResetAnalytics(_ context.Context, id string, includeBacktests bool, at time.Time) (model.AnalyticsReset, error) {
	reset := model.AnalyticsReset{ID: id, At: at, IncludeBacktests: includeBacktests, Deleted: map[string]int64{"topics": 3}}
	f.resets = append(f.resets, reset)
	return reset, nil
}

func (f *fakeDevTools) ListResets(_ context.Context, limit int64) ([]model.AnalyticsReset, error) {
	resets := []model.AnalyticsReset{}
	for i := len(f.resets) - 1; i >= 0 && int64(len(resets)) < limit; i-- {
		resets = append(resets, f.resets[i])
	}
	return resets, nil
}

func (f *fakeDevTools) LatestResetAt(context.Context) (*time.Time, error) {
	if len(f.resets) == 0 {
		return nil, nil
	}
	at := f.resets[len(f.resets)-1].At
	return &at, nil
}

func (f *fakeDevTools) ReclusterWindow(_ context.Context, at *time.Time, now time.Time) (model.ReclusterPreview, error) {
	f.asked = at
	preview := f.preview
	if at != nil {
		preview.EvaluatedAt = *at
	}
	return preview, nil
}

// newDevToolsHarness enables Processing and the dev tools store; the clock starts at 2026-11-12 08:00 UTC.
func newDevToolsHarness(t *testing.T) (*harness, *fakeDevTools) {
	t.Helper()
	h := newHarnessWith(t, processingParameters())
	tools := &fakeDevTools{}
	h.service.options.DevTools = tools
	return h, tools
}

// TestResetAnalyticsWaitsForIdleAndLiftsTheTimeRule refuses while a run is active, then lets live evaluation restart earlier.
func TestResetAnalyticsWaitsForIdleAndLiftsTheTimeRule(t *testing.T) {
	ctx := context.Background()
	h, tools := newDevToolsHarness(t)
	later := time.Date(2026, 11, 11, 0, 0, 0, 0, time.UTC)
	done := model.NewRun(key(), key(), model.KindEvaluate, nil, &later, processingParameters(), later)
	done.Status, done.Sealed = model.RunCompleted, &model.Sealed{EvaluatedAt: &later}
	finished := later.Add(time.Hour)
	done.FinishedAt = &finished
	h.store.runs[done.ID] = done
	earlier := later.Add(-48 * time.Hour)
	if _, _, err := h.service.CreateRunWithOverrides(ctx, key(), model.KindEvaluate, nil, &earlier, nil); !errors.Is(err, model.ErrEvaluationOutOfOrder) {
		t.Fatalf("before reset: err = %v", err)
	}

	active := model.NewRun(key(), key(), model.KindIngest, nil, nil, nil, h.now)
	h.store.runs[active.ID] = active
	if _, err := h.service.ResetAnalytics(ctx, false); !errors.Is(err, model.ErrRunAlreadyActive) {
		t.Fatalf("reset during a run: err = %v", err)
	}
	active.Status = model.RunCompleted
	h.store.runs[active.ID] = active

	reset, err := h.service.ResetAnalytics(ctx, true)
	if err != nil || !reset.IncludeBacktests || len(tools.resets) != 1 || !reset.At.Equal(h.now) {
		t.Fatalf("reset = %+v %v", reset, err)
	}
	if _, created, err := h.service.CreateRunWithOverrides(ctx, key(), model.KindEvaluate, nil, &earlier, nil); err != nil || !created {
		t.Fatalf("after reset an earlier T is allowed: created=%v err=%v", created, err)
	}
	if listed, err := h.service.ListResets(ctx); err != nil || len(listed) != 1 || listed[0].ID != reset.ID {
		t.Fatalf("reset history = %+v %v", listed, err)
	}
}

// TestReclusterCoversEveryDocument sets the cluster window and item age to the measured window at T.
func TestReclusterCoversEveryDocument(t *testing.T) {
	ctx := context.Background()
	h, tools := newDevToolsHarness(t)
	at := time.Date(2026, 11, 10, 4, 0, 0, 0, time.UTC)
	tools.preview = model.ReclusterPreview{EvaluatedAt: at, WindowHours: 1500, Documents: 66000}
	run, created, err := h.service.Recluster(ctx, key(), nil)
	if err != nil || !created || run.Kind != model.KindEvaluate || run.EvaluatedAt == nil || !run.EvaluatedAt.Equal(at) {
		t.Fatalf("recluster = %+v created=%v err=%v", run, created, err)
	}
	if run.Parameters.ClusterWindowHours != 1500 || run.Parameters.MaxItemAgeHours != 1500 {
		t.Fatalf("window = %d, age = %d", run.Parameters.ClusterWindowHours, run.Parameters.MaxItemAgeHours)
	}

	h, tools = newDevToolsHarness(t)
	tools.preview = model.ReclusterPreview{EvaluatedAt: at, WindowHours: 48}
	run, _, err = h.service.Recluster(ctx, key(), &at)
	if err != nil || run.Parameters.ClusterWindowHours != 48 || run.Parameters.MaxItemAgeHours != 720 || tools.asked == nil {
		t.Fatalf("a short window keeps the longer item age: %+v %v", run.Parameters, err)
	}

	tools.preview = model.ReclusterPreview{EvaluatedAt: at}
	var validation *model.ValidationError
	if _, _, err := h.service.Recluster(ctx, key(), &at); !errors.As(err, &validation) || validation.Field != "evaluated_at" {
		t.Fatalf("no documents: err = %v", err)
	}
}
