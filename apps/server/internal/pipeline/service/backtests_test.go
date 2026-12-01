package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// memoryBacktests keeps backtest series in memory with the repository's revision check.
type memoryBacktests struct {
	series map[string]model.BacktestSeries
}

func (m *memoryBacktests) Create(_ context.Context, series model.BacktestSeries) error {
	for _, existing := range m.series {
		if existing.Name == series.Name {
			return model.ErrBacktestNameTaken
		}
	}
	m.series[series.ID] = series
	return nil
}

func (m *memoryBacktests) FindByID(_ context.Context, id string) (model.BacktestSeries, error) {
	series, ok := m.series[id]
	if !ok {
		return series, model.ErrBacktestNotFound
	}
	return series, nil
}

func (m *memoryBacktests) List(context.Context) ([]model.BacktestSeries, error) {
	out := []model.BacktestSeries{}
	for _, series := range m.series {
		out = append(out, series)
	}
	return out, nil
}

func (m *memoryBacktests) ListOpen(ctx context.Context) ([]model.BacktestSeries, error) {
	all, _ := m.List(ctx)
	open := []model.BacktestSeries{}
	for _, series := range all {
		if series.IsOpen() {
			open = append(open, series)
		}
	}
	return open, nil
}

func (m *memoryBacktests) Save(_ context.Context, series model.BacktestSeries) (model.BacktestSeries, error) {
	if m.series[series.ID].Revision != series.Revision {
		return series, model.ErrBacktestControlConflict
	}
	series.Revision++
	m.series[series.ID] = series
	return series, nil
}

// withBacktests enables Processing and backtest series on a harness.
func withBacktests(t *testing.T) (*harness, *memoryBacktests) {
	t.Helper()
	h := newHarnessWith(t, processingParameters())
	store := &memoryBacktests{series: map[string]model.BacktestSeries{}}
	h.service.options.Backtests = store
	return h, store
}

// finish moves a stored run to a terminal status.
func (h *harness) finish(id string, status model.RunStatus) {
	run := h.store.runs[id]
	run.Status = status
	h.store.runs[id] = run
}

// TestBacktestSeriesRunsInOrder verifies that a series creates its runs one at a time in its namespace and completes.
func TestBacktestSeriesRunsInOrder(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	ctx := context.Background()
	from := h.now.Add(-12 * time.Hour)
	series, err := h.service.CreateBacktest(ctx, "live-week", from, h.now, 6, nil)
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	if _, err := h.service.CreateBacktest(ctx, "live-week", from, h.now, 6, nil); !errors.Is(err, model.ErrBacktestNameTaken) {
		t.Fatalf("expected the name to be taken, got %v", err)
	}

	var times []time.Time
	for i := range 3 {
		if err := h.service.advanceBacktests(ctx); err != nil {
			t.Fatalf("advance %d: %v", i, err)
		}
		current := store.series[series.ID]
		run := h.store.runs[current.ActiveRunID]
		if run.Kind != model.KindEvaluate || run.Trigger != model.TriggerBacktest || run.Parameters.TopicNamespace != "live-week" {
			t.Fatalf("unexpected run %+v", run)
		}
		times = append(times, *run.EvaluatedAt)
		// While the run is active the series waits.
		if err := h.service.advanceBacktests(ctx); err != nil || len(store.series[series.ID].RunIDs) != i+1 {
			t.Fatalf("series must wait for its active run: %v %+v", err, store.series[series.ID])
		}
		h.finish(run.ID, model.RunCompleted)
	}
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatalf("settle: %v", err)
	}
	done := store.series[series.ID]
	if done.Status != model.BacktestCompleted || done.Completed() != 3 || done.NextAt != nil {
		t.Fatalf("expected a completed series, got %+v", done)
	}
	if !times[0].Equal(from) || !times[2].Equal(h.now) {
		t.Fatalf("unexpected evaluation times %v", times)
	}
	// Live evaluation order ignores series runs.
	if latest, err := h.store.LatestEvaluatedAt(ctx, "", nil); err != nil || latest != nil {
		t.Fatalf("series runs must not count for live order, got %v %v", latest, err)
	}
}

// TestBacktestSeriesAppliesParameterOverrides verifies that series overrides reach every run and are validated up front.
func TestBacktestSeriesAppliesParameterOverrides(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	ctx := context.Background()
	if _, err := h.service.CreateBacktest(ctx, "bad-profile", h.now.Add(-6*time.Hour), h.now, 6,
		map[string]any{"embedding_profile": "missing"}); err == nil {
		t.Fatal("expected an unknown profile to be rejected")
	}
	series, err := h.service.CreateBacktest(ctx, "profile-run", h.now.Add(-6*time.Hour), h.now, 6,
		map[string]any{"embedding_profile": "e5-large", "min_cluster_size": int64(40)})
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatalf("advance: %v", err)
	}
	run := h.store.runs[store.series[series.ID].ActiveRunID]
	if run.Parameters.EmbeddingProfile != "e5-large" || run.Parameters.MinClusterSize != 40 || run.Parameters.TopicNamespace != "profile-run" {
		t.Fatalf("overrides not applied: %+v", run.Parameters)
	}
}

// TestBacktestSeriesWaitsFailsAndCancels verifies waiting for other runs, failure and cancellation.
func TestBacktestSeriesWaitsFailsAndCancels(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	ctx := context.Background()
	h.store.runs["ingest"] = model.PipelineRun{ID: "ingest", Kind: model.KindIngest, Status: model.RunRunning}
	series, err := h.service.CreateBacktest(ctx, "fails", h.now.Add(-6*time.Hour), h.now, 6, nil)
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil || len(store.series[series.ID].RunIDs) != 0 {
		t.Fatalf("series must wait for the active ingest: %v", err)
	}
	h.finish("ingest", model.RunCompleted)
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatalf("advance: %v", err)
	}
	h.finish(store.series[series.ID].ActiveRunID, model.RunFailed)
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatalf("settle: %v", err)
	}
	if failed := store.series[series.ID]; failed.Status != model.BacktestFailed || failed.Error == "" {
		t.Fatalf("expected a failed series, got %+v", failed)
	}
	failedRun := store.series[series.ID].RunIDs[0]
	if _, err := h.service.ControlBacktest(ctx, series.ID, BacktestResume); !errors.Is(err, model.ErrBacktestControlConflict) {
		t.Fatalf("resume of a failed series must conflict, got %v", err)
	}
	retried, err := h.service.ControlBacktest(ctx, series.ID, BacktestRetry)
	if err != nil || retried.Status != model.BacktestRunning || retried.ActiveRunID != failedRun || retried.Error != "" || retried.NextAt == nil {
		t.Fatalf("retry must resume the series at its failed run: %+v %v", retried, err)
	}
	if run := h.store.runs[failedRun]; run.ControlAction != model.ActionRetry {
		t.Fatalf("retrying the series must retry its failed run, got %q", run.ControlAction)
	}
	if _, err := h.service.ControlBacktest(ctx, series.ID, BacktestRetry); !errors.Is(err, model.ErrBacktestControlConflict) {
		t.Fatalf("retry of a running series must conflict, got %v", err)
	}
	if _, err := h.service.ControlBacktest(ctx, series.ID, BacktestCancel); err != nil {
		t.Fatalf("cancel the retried series: %v", err)
	}
	h.finish(failedRun, model.RunCancelled)

	other, err := h.service.CreateBacktest(ctx, "cancelled", h.now.Add(-6*time.Hour), h.now, 6, nil)
	if err != nil {
		t.Fatalf("create: %v", err)
	}
	if _, err := h.service.ControlBacktest(ctx, other.ID, BacktestResume); !errors.Is(err, model.ErrBacktestControlConflict) {
		t.Fatalf("resume of a running series must conflict, got %v", err)
	}
	if paused, err := h.service.ControlBacktest(ctx, other.ID, BacktestPause); err != nil || paused.Status != model.BacktestPaused {
		t.Fatalf("pause: %+v %v", paused, err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil || len(store.series[other.ID].RunIDs) != 0 {
		t.Fatalf("a paused series starts no run: %v", err)
	}
	if _, err := h.service.ControlBacktest(ctx, other.ID, BacktestResume); err != nil {
		t.Fatalf("resume: %v", err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatalf("advance: %v", err)
	}
	active := store.series[other.ID].ActiveRunID
	cancelled, err := h.service.ControlBacktest(ctx, other.ID, BacktestCancel)
	if err != nil || cancelled.Status != model.BacktestCancelled || cancelled.ActiveRunID != "" {
		t.Fatalf("cancel: %+v %v", cancelled, err)
	}
	if run := h.store.runs[active]; run.ControlAction != model.ActionCancel {
		t.Fatalf("cancelling the series must cancel its run, got %+v", run.ControlAction)
	}
	var validation *model.ValidationError
	if _, err := h.service.ControlBacktest(ctx, other.ID, "stop"); !errors.As(err, &validation) {
		t.Fatalf("expected an invalid action error, got %v", err)
	}
}
