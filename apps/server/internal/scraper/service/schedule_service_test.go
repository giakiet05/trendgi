package service

import (
	"context"
	"io"
	"log/slog"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

type scheduleConfigs struct{ items []model.ScraperConfig }

// FindAll returns the fixture configurations.
func (c scheduleConfigs) FindAll(context.Context) ([]model.ScraperConfig, error) { return c.items, nil }

type scheduleRuns struct {
	runs   map[string]model.ScraperRun
	active []model.ScraperRun
}

// ListActive returns the runs in progress.
func (r *scheduleRuns) ListActive(context.Context) ([]model.ScraperRun, error) { return r.active, nil }

// FindScheduled looks up a run by source and slot.
func (r *scheduleRuns) FindScheduled(_ context.Context, source model.Source, slot time.Time) (model.ScraperRun, error) {
	if run, ok := r.runs[string(source)+slot.UTC().String()]; ok {
		return run, nil
	}
	return model.ScraperRun{}, model.ErrScraperRunNotFound
}

type scheduleCreator struct {
	runs   *scheduleRuns
	calls  []string
	scopes []model.RunTargetScope
	result error
}

// CreateScheduled records the call and stores a run unless configured to fail.
func (c *scheduleCreator) CreateScheduled(_ context.Context, source model.Source, slot time.Time, scope model.RunTargetScope) (model.ScraperRun, bool, error) {
	c.calls = append(c.calls, string(source)+"@"+slot.UTC().Format(time.RFC3339))
	c.scopes = append(c.scopes, scope)
	if c.result != nil {
		return model.ScraperRun{}, false, c.result
	}
	run := model.ScraperRun{ID: "run-" + string(source), Source: source, Trigger: model.TriggerScheduled, ScheduledFor: &slot}
	c.runs.runs[string(source)+slot.UTC().String()] = run
	return run, true, nil
}

func scheduled(source model.Source, enabled, scheduleEnabled bool) model.ScraperConfig {
	return model.ScraperConfig{Source: source, IsEnabled: enabled, Schedule: model.Schedule{IsEnabled: scheduleEnabled,
		Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "00:00", IntervalMinutes: 360}}
}

// TestDispatchDueStartsEachSlotOnce starts enabled schedules once per slot and skips disabled sources.
func TestDispatchDueStartsEachSlotOnce(t *testing.T) {
	runs := &scheduleRuns{runs: map[string]model.ScraperRun{}}
	creator := &scheduleCreator{runs: runs}
	configs := scheduleConfigs{items: []model.ScraperConfig{
		scheduled(model.SourceTikTok, true, true), scheduled(model.SourceThreads, true, false), scheduled(model.SourceYouTube, false, true),
	}}
	configs.items[0].Schedule.TargetScope = model.RunTargetsSeeds
	service, err := NewScheduleService(configs, runs, creator, slog.New(slog.NewTextHandler(io.Discard, nil)), time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	// 14:30 UTC is 21:30 in Ho Chi Minh City, so the latest slot is 18:00 local (11:00 UTC).
	service.now = func() time.Time { return time.Date(2026, 11, 16, 14, 30, 0, 0, time.UTC) }
	for range 2 {
		if err := service.DispatchDue(context.Background()); err != nil {
			t.Fatal(err)
		}
	}
	if len(creator.calls) != 1 || creator.calls[0] != "tiktok@2026-11-16T11:00:00Z" {
		t.Fatalf("calls = %v", creator.calls)
	}
	if creator.scopes[0] != model.RunTargetsSeeds {
		t.Fatalf("schedule scope not passed: %v", creator.scopes)
	}
	service.now = func() time.Time { return time.Date(2026, 11, 16, 17, 1, 0, 0, time.UTC) }
	if err := service.DispatchDue(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(creator.calls) != 2 || creator.calls[1] != "tiktok@2026-11-16T17:00:00Z" {
		t.Fatalf("next slot calls = %v", creator.calls)
	}
}

// TestDispatchDueWaitsForSlotsAfterTheScheduleChange does not start a slot that passed before the
// schedule was enabled, and starts the first slot after it.
func TestDispatchDueWaitsForSlotsAfterTheScheduleChange(t *testing.T) {
	runs := &scheduleRuns{runs: map[string]model.ScraperRun{}}
	creator := &scheduleCreator{runs: runs}
	cfg := scheduled(model.SourceTikTok, true, true)
	// Enabled at 21:41 local with anchor 21:42: the latest slot is yesterday's 18:42.
	cfg.Schedule.AnchorTime = "21:42"
	cfg.UpdatedAt = time.Date(2026, 11, 16, 14, 41, 0, 0, time.UTC)
	service, err := NewScheduleService(scheduleConfigs{items: []model.ScraperConfig{cfg}}, runs, creator,
		slog.New(slog.NewTextHandler(io.Discard, nil)), time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	service.now = func() time.Time { return time.Date(2026, 11, 16, 14, 41, 30, 0, time.UTC) }
	if err := service.DispatchDue(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(creator.calls) != 0 {
		t.Fatalf("stale slot started: %v", creator.calls)
	}
	service.now = func() time.Time { return time.Date(2026, 11, 16, 14, 42, 5, 0, time.UTC) }
	if err := service.DispatchDue(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(creator.calls) != 1 || creator.calls[0] != "tiktok@2026-11-16T14:42:00Z" {
		t.Fatalf("calls = %v", creator.calls)
	}
}

// TestDispatchDueRetriesBusySources keeps trying a slot while the source has an active run.
func TestDispatchDueRetriesBusySources(t *testing.T) {
	runs := &scheduleRuns{runs: map[string]model.ScraperRun{}}
	creator := &scheduleCreator{runs: runs, result: model.ErrScraperRunAlreadyActive}
	service, err := NewScheduleService(scheduleConfigs{items: []model.ScraperConfig{scheduled(model.SourceTikTok, true, true)}}, runs, creator,
		slog.New(slog.NewTextHandler(io.Discard, nil)), time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	service.now = func() time.Time { return time.Date(2026, 11, 16, 14, 30, 0, 0, time.UTC) }
	_ = service.DispatchDue(context.Background())
	creator.result = nil
	_ = service.DispatchDue(context.Background())
	if len(creator.calls) != 2 || len(runs.runs) != 1 {
		t.Fatalf("busy slot not retried: calls=%v runs=%d", creator.calls, len(runs.runs))
	}
}
