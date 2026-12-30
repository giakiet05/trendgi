package pipelinemongo

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// TestBacktestRepository verifies unique names, optimistic saves and open-series listing against MongoDB.
func TestBacktestRepository(t *testing.T) {
	runs := newRunRepository(t)
	database := runs.collection.Database()
	ctx := context.Background()
	if err := EnsureBacktestIndexes(ctx, database); err != nil {
		t.Fatalf("indexes: %v", err)
	}
	repository, err := NewBacktestRepository(database)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	now := time.Date(2026, 11, 23, 0, 0, 0, 0, time.UTC)
	series := model.BacktestSeries{ID: newID(), Name: "live-week", From: now.Add(-6 * time.Hour), To: now, StepHours: 6,
		Status: model.BacktestRunning, RunIDs: []string{}, CreatedAt: now, UpdatedAt: now, Revision: 1}
	if err := repository.Create(ctx, series); err != nil {
		t.Fatalf("create: %v", err)
	}
	duplicate := series
	duplicate.ID = newID()
	if err := repository.Create(ctx, duplicate); !errors.Is(err, model.ErrBacktestNameTaken) {
		t.Fatalf("expected the name to be taken, got %v", err)
	}
	saved, err := repository.Save(ctx, model.BacktestSeries{ID: series.ID, Name: series.Name, Status: model.BacktestCompleted,
		RunIDs: []string{"run"}, StepHours: 6, Revision: 1})
	if err != nil || saved.Revision != 2 {
		t.Fatalf("save: %+v %v", saved, err)
	}
	if _, err := repository.Save(ctx, model.BacktestSeries{ID: series.ID, Revision: 1}); !errors.Is(err, model.ErrBacktestControlConflict) {
		t.Fatalf("a stale save must conflict, got %v", err)
	}
	open, err := repository.ListOpen(ctx)
	if err != nil || len(open) != 0 {
		t.Fatalf("a completed series is not open: %+v %v", open, err)
	}
	if found, err := repository.FindByID(ctx, "missing"); !errors.Is(err, model.ErrBacktestNotFound) {
		t.Fatalf("expected not found, got %+v %v", found, err)
	}
}

// TestLatestEvaluatedAtByNamespace verifies that live and series evaluation times are ordered separately.
func TestLatestEvaluatedAtByNamespace(t *testing.T) {
	runs := newRunRepository(t)
	ctx := context.Background()
	at := time.Date(2026, 11, 23, 0, 0, 0, 0, time.UTC)
	for _, namespace := range []string{"", "series-a"} {
		parameters := &model.ProcessingParameters{TopicNamespace: namespace}
		run := model.NewRun(newID(), newID(), model.KindEvaluate, nil, &at, parameters, at)
		run.Status = model.RunCompleted
		evaluated := at
		if namespace != "" {
			evaluated = at.Add(time.Hour)
		}
		run.Sealed = &model.Sealed{EvaluatedAt: &evaluated}
		if _, _, err := runs.Create(ctx, run); err != nil {
			t.Fatalf("create %q: %v", namespace, err)
		}
	}
	live, err := runs.LatestEvaluatedAt(ctx, "", nil)
	if err != nil || live == nil || !live.Equal(at) {
		t.Fatalf("live latest = %v %v", live, err)
	}
	series, err := runs.LatestEvaluatedAt(ctx, "series-a", nil)
	if err != nil || series == nil || !series.Equal(at.Add(time.Hour)) {
		t.Fatalf("series latest = %v %v", series, err)
	}
}

// TestWorkedTimes reads attempt times of the given runs only, and a series never stores its own.
func TestWorkedTimes(t *testing.T) {
	runs := newRunRepository(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 29, 5, 0, 0, 0, time.UTC)
	end := at.Add(90 * time.Second)
	run := model.NewRun(newID(), newID(), model.KindEvaluate, nil, &at, &model.ProcessingParameters{}, at)
	run.Steps[0].Attempts = []model.Attempt{{Number: 1, Status: model.StepCompleted, StartedAt: &at, FinishedAt: &end}}
	run.Steps[1].Attempts = []model.Attempt{{Number: 1, Status: model.StepRunning, StartedAt: &end}}
	if _, _, err := runs.Create(ctx, run); err != nil {
		t.Fatal(err)
	}
	times, err := runs.WorkedTimes(ctx, []string{run.ID, "missing"})
	if err != nil || len(times) != 1 || times[run.ID].MS != 90_000 || times[run.ID].Since == nil || !times[run.ID].Since.Equal(end) {
		t.Fatalf("times = %+v, %v", times, err)
	}
	series, err := NewBacktestRepository(runs.collection.Database())
	if err != nil {
		t.Fatal(err)
	}
	if err := series.Create(ctx, model.BacktestSeries{ID: "s", Name: "s", RunIDs: []string{run.ID}, Worked: times[run.ID]}); err != nil {
		t.Fatal(err)
	}
	if found, err := series.FindByID(ctx, "s"); err != nil || found.Worked != (model.Worked{}) {
		t.Fatalf("stored time = %+v, %v", found.Worked, err)
	}
}
