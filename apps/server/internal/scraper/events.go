package scraper

import (
	"context"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
)

// publishingRuns announces every stored change of a scraper run (v0.6 round 2, SSE).
type publishingRuns struct {
	*scrapermongo.RunRepository
	events events.Publisher
}

// announce publishes the run's current state after a successful write.
func (r publishingRuns) announce(run model.ScraperRun) {
	r.events.Publish(events.Event{Type: events.TypeScraperRun, ID: run.ID, Source: string(run.Source), Status: string(run.Status)})
}

// Create stores a run and announces it when it is new.
func (r publishingRuns) Create(ctx context.Context, run model.ScraperRun) (model.ScraperRun, bool, error) {
	stored, created, err := r.RunRepository.Create(ctx, run)
	if err == nil && created {
		r.announce(stored)
	}
	return stored, created, err
}

// SaveProgress stores a run's progress and announces it.
func (r publishingRuns) SaveProgress(ctx context.Context, run model.ScraperRun) (model.ScraperRun, error) {
	stored, err := r.RunRepository.SaveProgress(ctx, run)
	if err == nil {
		r.announce(stored)
	}
	return stored, err
}

// RequestControl stores a control request and announces it.
func (r publishingRuns) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.ScraperRun, error) {
	stored, err := r.RunRepository.RequestControl(ctx, id, expected, action, now)
	if err == nil {
		r.announce(stored)
	}
	return stored, err
}

// publishingLogs announces scraper log lines pulled into run_logs.
type publishingLogs struct {
	*runlogs.Repository
	events events.Publisher
}

// AppendScraper stores pulled lines and announces them when there were any.
func (r publishingLogs) AppendScraper(ctx context.Context, runID string, lines []runlogs.ScraperLine) error {
	err := r.Repository.AppendScraper(ctx, runID, lines)
	if err == nil && len(lines) > 0 {
		r.events.Publish(events.Event{Type: events.TypeRunLog, ID: runID, Source: "scraper"})
	}
	return err
}

// publishingConfigs announces source configuration changes.
type publishingConfigs struct {
	*scrapermongo.ConfigRepository
	events events.Publisher
}

// Replace stores a configuration and announces it.
func (r publishingConfigs) Replace(ctx context.Context, source model.Source, expectedRevision int64, replacement model.ConfigReplacement) (model.ScraperConfig, error) {
	stored, err := r.ConfigRepository.Replace(ctx, source, expectedRevision, replacement)
	if err == nil {
		r.events.Publish(events.Event{Type: events.TypeScraperConfig, Source: string(source)})
	}
	return stored, err
}

// publishingQueue announces sources an admin resumed, so open pages reload their status.
type publishingQueue struct {
	*service.QueueService
	events events.Publisher
}

// Resume resumes a source and announces it as a configuration change.
func (q publishingQueue) Resume(ctx context.Context, source model.Source) error {
	err := q.QueueService.Resume(ctx, source)
	if err == nil {
		q.events.Publish(events.Event{Type: events.TypeScraperConfig, Source: string(source)})
	}
	return err
}

// SaveSettings stores queue settings and announces them as a configuration change.
func (q publishingQueue) SaveSettings(ctx context.Context, source model.Source, expectedRevision int64, values map[string]float64) (model.QueueSettingsView, error) {
	view, err := q.QueueService.SaveSettings(ctx, source, expectedRevision, values)
	if err == nil {
		q.events.Publish(events.Event{Type: events.TypeScraperConfig, Source: string(source)})
	}
	return view, err
}
