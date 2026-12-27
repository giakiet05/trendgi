package scrapermongo

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestQueueRepositoryRoundTrip persists crawl states, source state and run settlement.
func TestQueueRepositoryRoundTrip(t *testing.T) {
	runs := newRunIntegrationRepository(t)
	ctx := context.Background()
	database := runs.collection.Database()
	if err := EnsureQueueIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	repo, err := NewQueueRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC().Truncate(time.Millisecond)
	rate := 12.5
	state := model.CrawlState{ID: "threads:SEED:a", Source: model.SourceThreads, Kind: model.TargetKindSeed, Key: "a", NextDueAt: now, PostsPerDay: &rate, UpdatedAt: now}
	for range 2 {
		if err := repo.SaveStates(ctx, []model.CrawlState{state}); err != nil {
			t.Fatal(err)
		}
	}
	states, err := repo.States(ctx, model.SourceThreads)
	if err != nil || len(states) != 1 || *states[state.ID].PostsPerDay != rate || !states[state.ID].NextDueAt.Equal(now) {
		t.Fatalf("states = %+v, %v", states, err)
	}
	if fresh, err := repo.Source(ctx, model.SourceTikTok); err != nil || fresh.Source != model.SourceTikTok {
		t.Fatalf("fresh = %+v, %v", fresh, err)
	}
	if err := repo.SaveSource(ctx, model.SourceQueueState{Source: model.SourceTikTok, FailedRuns: 2, NextBatchAt: &now}); err != nil {
		t.Fatal(err)
	}
	if stored, err := repo.Source(ctx, model.SourceTikTok); err != nil || stored.FailedRuns != 2 || stored.NextBatchAt == nil || !stored.NextBatchAt.Equal(now) {
		t.Fatalf("stored = %+v, %v", stored, err)
	}
	stopped := model.SourceQueueState{Source: model.SourceTikTok, StoppedAt: &now, StopReason: "AUTH_REQUIRED", PausedUntil: &now, FailedRuns: 3, BlockedRuns: 3, TargetDelaySeconds: 60,
		KeywordsPausedUntil: &now, BlockedSearchRuns: 2}
	if err := repo.SaveSource(ctx, stopped); err != nil {
		t.Fatal(err)
	}
	if err := repo.ResumeSource(ctx, model.SourceTikTok); err != nil {
		t.Fatal(err)
	}
	if resumed, err := repo.Source(ctx, model.SourceTikTok); err != nil || resumed != (model.SourceQueueState{Source: model.SourceTikTok, TargetDelaySeconds: 60}) {
		t.Fatalf("resumed = %+v, %v", resumed, err)
	}

	run, _, err := runs.Create(ctx, runFixture(1))
	if err != nil {
		t.Fatal(err)
	}
	if pending, err := repo.Unsettled(ctx, run.Source, now.Add(-time.Hour)); err != nil || len(pending) != 0 {
		t.Fatalf("active run returned: %v, %v", pending, err)
	}
	run.Status, run.FinishedAt = model.RunCompleted, &now
	run.TargetResults = []model.TargetResult{{Kind: model.TargetKindSeed, Key: "a", State: model.TargetCompleted, PostsPerDay: 4, LatestPublishedAt: &now}}
	if _, err := runs.SaveProgress(ctx, run); err != nil {
		t.Fatal(err)
	}
	pending, err := repo.Unsettled(ctx, run.Source, now.Add(-time.Hour))
	if err != nil || len(pending) != 1 || pending[0].TargetResults[0].PostsPerDay != 4 {
		t.Fatalf("pending = %+v, %v", pending, err)
	}
	// Counting searches includes settled runs and leaves out runs finished before the quota day.
	counted, err := repo.FinishedSince(ctx, run.Source, now)
	if err != nil || len(counted) != 1 || counted[0].StartedAt == nil != (run.StartedAt == nil) || len(counted[0].Input.Targets) != len(run.Input.Targets) ||
		counted[0].Input.Targets[0].Kind != run.Input.Targets[0].Kind || counted[0].TargetResults[0].State != model.TargetCompleted {
		t.Fatalf("counted = %+v, %v", counted, err)
	}
	if older, err := repo.FinishedSince(ctx, run.Source, now.Add(time.Millisecond)); err != nil || len(older) != 0 {
		t.Fatalf("older run returned: %v, %v", older, err)
	}
	if err := repo.MarkSettled(ctx, run.ID, now); err != nil {
		t.Fatal(err)
	}
	if pending, err := repo.Unsettled(ctx, run.Source, now.Add(-time.Hour)); err != nil || len(pending) != 0 {
		t.Fatalf("settled run returned: %v, %v", pending, err)
	}
	if counted, err := repo.FinishedSince(ctx, run.Source, now); err != nil || len(counted) != 1 {
		t.Fatalf("settled run not counted: %v, %v", counted, err)
	}
}

// TestQueueSettingsRevisions stores settings per source and refuses a save based on an older revision.
func TestQueueSettingsRevisions(t *testing.T) {
	ctx := context.Background()
	repo, err := NewQueueRepository(newRunIntegrationRepository(t).collection.Database())
	if err != nil {
		t.Fatal(err)
	}
	if fresh, err := repo.Settings(ctx, model.SourceFacebook); err != nil || fresh.Revision != 0 || len(fresh.Values) != 0 {
		t.Fatalf("fresh = %+v, %v", fresh, err)
	}
	now := time.Now().UTC().Truncate(time.Millisecond)
	settings := model.StoredQueueSettings{Source: model.SourceFacebook, Values: map[string]float64{"targets_per_day": 900}, UpdatedAt: &now}
	first, err := repo.SaveSettings(ctx, settings)
	if err != nil || first.Revision != 1 {
		t.Fatalf("first = %+v, %v", first, err)
	}
	if _, err := repo.SaveSettings(ctx, settings); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("second creation = %v", err)
	}
	first.Values = map[string]float64{"rate_weight": 0.5}
	if second, err := repo.SaveSettings(ctx, first); err != nil || second.Revision != 2 {
		t.Fatalf("second = %+v, %v", second, err)
	}
	if _, err := repo.SaveSettings(ctx, first); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("stale save = %v", err)
	}
	if stored, err := repo.Settings(ctx, model.SourceFacebook); err != nil || stored.Revision != 2 || len(stored.Values) != 1 || stored.Values["rate_weight"] != 0.5 || !stored.UpdatedAt.Equal(now) {
		t.Fatalf("stored = %+v, %v", stored, err)
	}
}
