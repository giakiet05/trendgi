package service

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"io"
	"log/slog"
	"testing"
	"time"
)

// TestLiveMediaProgress persists archive counts without assigning terminal health.
func TestLiveMediaProgress(t *testing.T) {
	count, smaller := int64(4), int64(2)
	now := time.Now().UTC()
	repository := &memoryRunRepository{run: model.ScraperRun{ID: runCommandID, Status: model.RunRunning, Counts: model.RunCounts{TargetsRequested: 5}}}
	service := &RunService{deps: RunDependencies{Runs: repository, Logger: slog.New(slog.NewTextHandler(io.Discard, nil))}, now: func() time.Time { return now }}
	snapshot := model.PollSnapshot{PollID: runPollID, State: model.RunRunning, StartedAt: &now, Progress: &model.PollProgress{ItemsPublished: 3, MediaCounts: model.MediaCounts{MediaDiscovered: &count, MediaStored: &count}}}
	result, err := service.apply(context.Background(), repository.run, snapshot)
	if err != nil {
		t.Fatal(err)
	}
	if result.HealthStatus != nil || result.Counts.ItemsPublished != 3 || result.Counts.TargetsRequested != 5 || result.Counts.MediaStored == nil || *result.Counts.MediaStored != 4 {
		t.Fatalf("invalid live progress: %+v", result)
	}
	snapshot.Progress.ItemsPublished = 2
	snapshot.Progress.MediaStored = &smaller
	result, err = service.apply(context.Background(), result, snapshot)
	if err != nil || result.Counts.ItemsPublished != 3 || *result.Counts.MediaStored != 4 {
		t.Fatal("stale progress regressed counters")
	}
}
