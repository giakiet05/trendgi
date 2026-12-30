package service

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// memoryBacktests keeps backtest series in memory with the repository's revision check.
type memoryBacktests struct {
	series map[string]model.BacktestSeries
}

// TestBacktestFreezesConfigurationAcrossTicksAndRestart verifies that live changes cannot alter a stored series.
func TestBacktestFreezesConfigurationAcrossTicksAndRestart(t *testing.T) {
	t.Parallel()
	h, config := configHarness(t)
	store := &memoryBacktests{series: map[string]model.BacktestSeries{}}
	h.service.options.Backtests = store
	ctx := context.Background()
	sources := []string{"threads", "news"}
	series, err := h.service.CreateBacktest(ctx, "frozen-series", h.now.Add(-12*time.Hour), h.now, 6,
		map[string]any{"analysis_mode": "none", "data_sources": sources, "seed": 9.0})
	if err != nil {
		t.Fatal(err)
	}
	sources[0] = "youtube"
	if series.Parameters == nil || series.Parameters.AnalysisMode != "none" || series.ConfigRevision != 1 || len(series.Overrides) != 3 ||
		series.Parameters.TopicNamespace != "" || config.config.Parameters.AnalysisMode != "full" || config.config.Parameters.DataSources != nil {
		t.Fatalf("unexpected snapshot/provenance or changed live config: %+v %+v", series, config.config)
	}
	if _, err := h.service.UpdateConfig(ctx, 1, map[string]any{"min_cluster_size": 250.0, "trend.open_min_posts": 120.0}, "live changed"); err != nil {
		t.Fatal(err)
	}
	for tick := range 3 {
		if tick == 1 {
			// Recreate the service using the same durable stores, as after a server restart.
			restarted := newHarnessWith(t, h.service.options.Processing)
			restarted.service.runs, restarted.service.options.Config, restarted.service.options.Backtests = h.store, config, store
			h.service = restarted.service
		}
		if err := h.service.advanceBacktests(ctx); err != nil {
			t.Fatalf("tick %d: %v", tick, err)
		}
		run := h.store.runs[store.series[series.ID].ActiveRunID]
		if run.Parameters.MinClusterSize != 100 || run.Parameters.Trend.OpenMinPosts != 40 || run.Parameters.Seed != 9 ||
			run.Parameters.AnalysisMode != "none" ||
			!reflect.DeepEqual(run.Parameters.DataSources, []string{"news", "threads"}) || run.ConfigRevision != 1 || len(run.Overrides) != 3 {
			t.Fatalf("tick %d changed parameters/provenance: %+v", tick, run)
		}
		// A caller mutating one returned run cannot affect the pinned parameters of future ticks.
		run.Parameters.Trend.OpenMinPosts = 50
		run.Parameters.DataSources[0] = "facebook"
		h.finish(run.ID, model.RunCompleted)
	}
}

// TestLegacyBacktestPinsPriorRunOrCurrentConfigurationOnce covers upgrades of series without a snapshot.
func TestLegacyBacktestPinsPriorRunOrCurrentConfigurationOnce(t *testing.T) {
	t.Parallel()
	for _, priorRun := range []bool{false, true} {
		t.Run(map[bool]string{false: "no-prior-run", true: "prior-run"}[priorRun], func(t *testing.T) {
			h, store := withBacktests(t)
			ctx := context.Background()
			from := h.now.Add(-6 * time.Hour)
			legacy := model.BacktestSeries{ID: "legacy", Name: "legacy-series", From: from, To: h.now, StepHours: 6,
				Status: model.BacktestRunning, NextAt: &from, ParameterOverrides: map[string]any{"seed": int64(17)}, Revision: 1}
			wantSeed := int64(17)
			if priorRun {
				previous := model.NewRun("prior", "prior-command", model.KindEvaluate, nil, &from, processingParameters(), h.now)
				previous.Status, previous.ConfigRevision = model.RunCompleted, 7
				previous.Parameters.Seed, previous.Parameters.TopicNamespace = 23, legacy.Name
				previous.Overrides = []model.ConfigChange{{Key: "seed", Before: 42.0, After: 23.0}}
				h.store.runs[previous.ID], legacy.RunIDs, wantSeed = previous, []string{previous.ID}, 23
			}
			store.series[legacy.ID] = legacy
			for tick := range 2 {
				if err := h.service.advanceBacktests(ctx); err != nil {
					t.Fatal(err)
				}
				pinned := store.series[legacy.ID]
				run := h.store.runs[pinned.ActiveRunID]
				if pinned.Parameters == nil || pinned.Parameters.TopicNamespace != "" || run.Parameters.Seed != wantSeed ||
					(priorRun && (pinned.ConfigRevision != 7 || run.ConfigRevision != 7 || len(run.Overrides) != 1)) {
					t.Fatalf("legacy snapshot tick %d: %+v %+v", tick, pinned, run)
				}
				h.service.options.Processing.Seed = 999
				h.finish(run.ID, model.RunCompleted)
			}
		})
	}
}

// TestBacktestRetryRetainsFrozenConfiguration checks that retry and following ticks preserve the original parameters.
func TestBacktestRetryRetainsFrozenConfiguration(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	ctx := context.Background()
	series, err := h.service.CreateBacktest(ctx, "frozen-retry", h.now.Add(-6*time.Hour), h.now, 6, map[string]any{"analysis_mode": "none"})
	if err != nil {
		t.Fatal(err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatal(err)
	}
	failedID := store.series[series.ID].ActiveRunID
	h.finish(failedID, model.RunFailed)
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatal(err)
	}
	h.service.options.Processing.AnalysisMode = "full"
	retried, err := h.service.ControlBacktest(ctx, series.ID, BacktestRetry)
	if err != nil || retried.ActiveRunID != failedID || h.store.runs[failedID].Parameters.AnalysisMode != "none" {
		t.Fatalf("retry changed snapshot: %+v %v", retried, err)
	}
	h.finish(failedID, model.RunCompleted)
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatal(err)
	}
	next := h.store.runs[store.series[series.ID].ActiveRunID]
	if next.ID == failedID || next.Parameters.AnalysisMode != "none" {
		t.Fatalf("next tick changed snapshot: %+v", next)
	}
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

// TestBacktestKeepsItsLanguageModels pauses a series when the worker changes model and continues it once restored.
func TestBacktestKeepsItsLanguageModels(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	ctx := context.Background()
	series, err := h.service.CreateBacktest(ctx, "qwen-week", h.now.Add(-12*time.Hour), h.now, 6, nil)
	if err != nil || series.Models == nil || *series.Models != lunaModels {
		t.Fatalf("create: %+v %v", series.Models, err)
	}
	other := lunaModels
	other.DecisionModel, other.ResponseModel = "qwen", "qwen"
	h.worker.models = &other
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatal(err)
	}
	paused := store.series[series.ID]
	if paused.Status != model.BacktestPaused || len(paused.RunIDs) != 0 || !strings.Contains(paused.Error, "qwen") || !strings.Contains(paused.Error, "gpt-6-luna") {
		t.Fatalf("a changed model must pause the series: %+v", paused)
	}
	restored := lunaModels
	h.worker.models = &restored
	if _, err := h.service.ControlBacktest(ctx, series.ID, "resume"); err != nil {
		t.Fatal(err)
	}
	if err := h.service.advanceBacktests(ctx); err != nil {
		t.Fatal(err)
	}
	if resumed := store.series[series.ID]; resumed.Status != model.BacktestRunning || len(resumed.RunIDs) != 1 || resumed.Error != "" {
		t.Fatalf("resumed: %+v", resumed)
	}
}

// TestBacktestNeedsALanguageModelUnlessTurnedOff refuses an LLM series on a worker without one, and never asks for
// a model when the series runs without the LLM.
func TestBacktestNeedsALanguageModelUnlessTurnedOff(t *testing.T) {
	t.Parallel()
	h, _ := withBacktests(t)
	ctx := context.Background()
	h.worker.models = nil
	var validation *model.ValidationError
	if _, err := h.service.CreateBacktest(ctx, "with-llm", h.now.Add(-6*time.Hour), h.now, 6, nil); !errors.As(err, &validation) || validation.Field != "analysis_mode" {
		t.Fatalf("worker without an LLM: %v", err)
	}
	h.worker.modelsErr = model.ErrWorkerUnavailable
	if _, err := h.service.CreateBacktest(ctx, "with-llm", h.now.Add(-6*time.Hour), h.now, 6, nil); !errors.Is(err, model.ErrWorkerUnavailable) {
		t.Fatalf("unreachable worker: %v", err)
	}
	series, err := h.service.CreateBacktest(ctx, "without-llm", h.now.Add(-6*time.Hour), h.now, 6, map[string]any{"analysis_mode": "none"})
	if err != nil || series.Models != nil {
		t.Fatalf("series without the LLM: %+v %v", series.Models, err)
	}
}

// TestRetiredBacktestCannotContinue fails a series frozen with the retired rules instead of sending them to the worker.
func TestRetiredBacktestCannotContinue(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	from := h.now.Add(-6 * time.Hour)
	store.series["old"] = model.BacktestSeries{ID: "old", Name: "old-series", From: from, To: h.now, StepHours: 6, Status: model.BacktestRunning,
		NextAt: &from, Revision: 1, Parameters: &model.ProcessingParameters{MinClusterSize: 30}}
	if err := h.service.advanceBacktests(context.Background()); err != nil {
		t.Fatal(err)
	}
	if series := store.series["old"]; series.Status != model.BacktestFailed || series.Error == "" || len(series.RunIDs) != 0 || len(h.worker.commands) != 0 {
		t.Fatalf("retired series: %+v", series)
	}
}

// TestBacktestTimeSumsItsRuns adds the running time of every run of a series and nothing between them.
func TestBacktestTimeSumsItsRuns(t *testing.T) {
	t.Parallel()
	h, store := withBacktests(t)
	start := h.now.Add(-10 * time.Hour)
	for hour, id := range []string{"run-a", "run-b", "other"} {
		from := start.Add(time.Duration(hour) * time.Hour)
		to := from.Add(5 * time.Minute)
		attempts := []model.Attempt{{Status: model.StepCompleted, StartedAt: &from, FinishedAt: &to}}
		h.store.runs[id] = model.PipelineRun{ID: id, Steps: []model.Step{{Attempts: attempts}}}
	}
	store.series["one"] = model.BacktestSeries{ID: "one", Status: model.BacktestPaused, RunIDs: []string{"run-a", "run-b", "deleted"}}
	store.series["empty"] = model.BacktestSeries{ID: "empty", Status: model.BacktestRunning}
	all, err := h.service.ListBacktests(context.Background())
	if err != nil || len(all) != 2 {
		t.Fatalf("list = %+v, %v", all, err)
	}
	for _, series := range all {
		if want := map[string]int64{"one": 600_000, "empty": 0}[series.ID]; series.MS != want || series.Since != nil {
			t.Errorf("%s ran %d ms since %v, want %d", series.ID, series.MS, series.Since, want)
		}
	}
	if one, err := h.service.GetBacktest(context.Background(), "one"); err != nil || one.MS != 600_000 {
		t.Errorf("one = %+v, %v", one.Worked, err)
	}
}
