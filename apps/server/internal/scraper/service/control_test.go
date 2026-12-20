package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// controlRepository supplies durable intent semantics for service restart tests.
type controlRepository struct{ *memoryRunRepository }

// RequestControl models the atomic intent write; Mongo CAS is tested separately.
func (r *controlRepository) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.ScraperRun, error) {
	run, err := r.FindByID(ctx, id)
	if err != nil {
		return run, err
	}
	if run.ControlRevision == expected+1 && run.ControlAction == action {
		return run, nil
	}
	if run.ControlRevision != expected {
		return run, model.ErrControlConflict
	}
	status, err := model.ControlTransition(run.Status, action)
	if err != nil {
		return run, err
	}
	run.ControlAction, run.ControlRevision, run.Status = action, expected+1, status
	run.ControlRequestedAt, run.UpdatedAt = &now, now
	r.run = run
	return run, nil
}

// controlClient verifies intent persistence before delivery and simulates retries.
type controlClient struct {
	*fakePollClient
	repository *controlRepository
	calls      int
	failure    error
}

// Control returns a confirmed state or a simulated temporary transport failure.
func (c *controlClient) Control(_ context.Context, _ model.Source, _ string, action string, revision int64) (model.PollSnapshot, error) {
	c.calls++
	if c.repository.run.ControlRevision != revision || c.repository.run.ControlAction != action {
		return model.PollSnapshot{}, errors.New("control was not persisted before delivery")
	}
	return c.snapshot, c.failure
}

// TestControlPersistsAndRecovers covers ambiguous delivery, restart, and ordered snapshots.
func TestControlPersistsAndRecovers(t *testing.T) {
	s, memory, fake, cfg, _, _ := runHarness(t)
	repository := &controlRepository{memory}
	client := &controlClient{fakePollClient: fake, repository: repository, failure: model.ErrScraperUnavailable}
	s.deps.Runs, s.deps.Client = repository, client
	ctx := context.Background()
	run, _, err := s.CreateManual(ctx, model.SourceThreads, runCommandID, model.RunTargetsAll)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	fake.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunRunning, AcceptedAt: now, StartedAt: &now, SnapshotRevision: 2}
	run, err = s.GetRun(ctx, run.ID)
	if err != nil {
		t.Fatal(err)
	}
	cfg.config.IsEnabled = false
	run, err = s.ControlRun(ctx, run.ID, "pause", 0)
	if err != nil || run.Status != model.RunPauseRequested || run.ControlRevision != 1 {
		t.Fatalf("lost pending intent: %#v %v", run, err)
	}
	if _, err := s.ControlRun(ctx, run.ID, "resume", 1); !errors.Is(err, model.ErrControlConflict) {
		t.Fatal(err)
	}
	// Recreate the service using only persisted dependencies, as on backend restart.
	restarted, err := NewRunService(s.deps, s.options)
	if err != nil {
		t.Fatal(err)
	}
	client.failure = nil
	fake.snapshot.State, fake.snapshot.ControlRevision, fake.snapshot.SnapshotRevision = model.RunPaused, 1, 4
	run, err = restarted.GetRun(ctx, run.ID)
	if err != nil || run.Status != model.RunPaused || run.AcknowledgedControlRevision != 1 {
		t.Fatalf("resume tracker: %#v %v", run, err)
	}
	stale := fake.snapshot
	stale.State, stale.SnapshotRevision = model.RunRunning, 3
	run, err = restarted.apply(ctx, run, stale)
	if err != nil || run.Status != model.RunPaused {
		t.Fatalf("snapshot regressed: %#v %v", run, err)
	}
	stale.SnapshotRevision = 0
	run, err = restarted.apply(ctx, run, stale)
	if err != nil || run.Status != model.RunPaused || run.SnapshotRevision != 4 {
		t.Fatalf("legacy snapshot regressed versioned run: %#v %v", run, err)
	}
	fake.snapshot.State, fake.snapshot.ControlRevision, fake.snapshot.SnapshotRevision = model.RunRunning, 2, 6
	run, err = restarted.ControlRun(ctx, run.ID, "resume", 1)
	if err != nil || run.Status != model.RunRunning {
		t.Fatalf("disabled source resume: %#v %v", run, err)
	}
	fake.snapshot.State, fake.snapshot.ControlRevision, fake.snapshot.SnapshotRevision = model.RunCancelled, 3, 8
	fake.snapshot.FinishedAt = &now
	fake.snapshot.Progress = &model.PollProgress{ItemsPublished: 7}
	run, err = restarted.ControlRun(ctx, run.ID, "cancel", 2)
	if err != nil || run.Status != model.RunCancelled || run.Counts.ItemsPublished != 7 {
		t.Fatalf("cancel: %#v %v", run, err)
	}
	if _, err := restarted.ControlRun(ctx, run.ID, "cancel", 2); err != nil {
		t.Fatalf("replay: %v", err)
	}
	if _, err := restarted.ControlRun(ctx, run.ID, "pause", 0); !errors.Is(err, model.ErrControlConflict) {
		t.Fatal(err)
	}
}

// TestCompletionWinsControlRace preserves an observed completed outcome over a late cancel.
func TestCompletionWinsControlRace(t *testing.T) {
	s, memory, fake, _, _, _ := runHarness(t)
	repository := &controlRepository{memory}
	client := &controlClient{fakePollClient: fake, repository: repository, failure: model.ErrControlConflict}
	s.deps.Runs, s.deps.Client = repository, client
	run, _, err := s.CreateManual(context.Background(), model.SourceThreads, runCommandID, model.RunTargetsAll)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	fake.snapshot = model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunCompleted, AcceptedAt: now, FinishedAt: &now, SnapshotRevision: 3, Result: &model.PollResult{HealthStatus: "HEALTHY", RunCounts: model.RunCounts{TargetsRequested: 2}}}
	run, err = s.ControlRun(context.Background(), run.ID, "cancel", 0)
	if err != nil || run.Status != model.RunCompleted {
		t.Fatalf("completion lost: %#v %v", run, err)
	}
}

// TestCancellationFlushFailureRemainsActionable retains confirmed counts and publish error identity.
func TestCancellationFlushFailureRemainsActionable(t *testing.T) {
	s, repo, _, _, _, _ := runHarness(t)
	now := time.Now().UTC()
	repo.run = model.ScraperRun{ID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, Status: model.RunCancelRequested, ControlRevision: 1, ControlAction: "cancel", Revision: 1}
	run, err := s.apply(context.Background(), repo.run, model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunFailed, FinishedAt: &now, ControlRevision: 1, SnapshotRevision: 4, Error: &model.RunError{Code: "PUBLISH_FAILED"}, Result: &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: 5, ItemsPublished: 2}}})
	if err != nil || run.Status != model.RunFailed || run.Error.Code != "PUBLISH_FAILED" || run.Counts.ItemsPublished != 2 || run.Counts.TargetsFailed != 0 {
		t.Fatalf("publish outcome lost: %#v %v", run, err)
	}
}

// TestPauseDurationAccumulatesAcrossResumeAndIgnoresDuplicateSnapshot verifies paused_at and paused_duration_ms tracking.
func TestPauseDurationAccumulatesAcrossResumeAndIgnoresDuplicateSnapshot(t *testing.T) {
	s, repo, _, _, _, _ := runHarness(t)
	base := time.Date(2026, 12, 20, 4, 0, 0, 0, time.UTC)
	clock := base
	s.now = func() time.Time { return clock }

	started := base
	repo.run = model.ScraperRun{ID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, Status: model.RunPauseRequested, StartedAt: &started, ControlRevision: 1, ControlAction: "pause", SnapshotRevision: 1, Revision: 1}

	// Transition to PAUSED at t+10s sets paused_at.
	clock = base.Add(10 * time.Second)
	run, err := s.apply(context.Background(), repo.run, model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunPaused, StartedAt: &started, ControlRevision: 1, SnapshotRevision: 2})
	if err != nil || run.Status != model.RunPaused || run.PausedAt == nil || !run.PausedAt.Equal(clock) || run.PausedDurationMs != 0 {
		t.Fatalf("pause transition failed: %#v %v", run, err)
	}

	// Duplicate PAUSED snapshot at t+25s must not overwrite paused_at or accumulate duration.
	clock = base.Add(25 * time.Second)
	run, err = s.apply(context.Background(), run, model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunPaused, StartedAt: &started, ControlRevision: 1, SnapshotRevision: 2})
	if err != nil || run.PausedAt == nil || !run.PausedAt.Equal(base.Add(10*time.Second)) || run.PausedDurationMs != 0 {
		t.Fatalf("duplicate pause snapshot mutated timing: %#v %v", run, err)
	}

	// Transition back to RUNNING at t+40s accumulates 30s (30000ms) and clears paused_at.
	clock = base.Add(40 * time.Second)
	run.ControlRevision = 2
	run.ControlAction = "resume"
	run, err = s.apply(context.Background(), run, model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunRunning, StartedAt: &started, ControlRevision: 2, SnapshotRevision: 3})
	if err != nil || run.Status != model.RunRunning || run.PausedAt != nil || run.PausedDurationMs != 30000 {
		t.Fatalf("resume accumulation failed: %#v %v", run, err)
	}

	// Completing at t+60s preserves accumulated paused_duration_ms.
	clock = base.Add(60 * time.Second)
	finished := clock
	run, err = s.apply(context.Background(), run, model.PollSnapshot{PollID: runPollID, CommandID: runCommandID, Source: model.SourceThreads, State: model.RunCompleted, StartedAt: &started, FinishedAt: &finished, ControlRevision: 2, SnapshotRevision: 4})
	if err != nil || run.Status != model.RunCompleted || run.PausedAt != nil || run.PausedDurationMs != 30000 {
		t.Fatalf("completion lost paused_duration_ms: %#v %v", run, err)
	}
}
