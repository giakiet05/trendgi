package service

import (
	"context"
	"errors"
	"github.com/giakiet05/thesis/apps/server/internal/schedule"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// SummaryRunRepository supplies the most recent persisted run for a source.
type SummaryRunRepository interface {
	List(context.Context, model.RunListOptions) (model.RunPage, error)
}

// ReadinessClient probes private services with a bounded caller context.
type ReadinessClient interface {
	Readiness(context.Context, model.Source) (model.ServiceStatus, error)
}

// SummaryService assembles current configuration, readiness, and last-run metadata.
type SummaryService struct {
	configs RunConfigRepository
	runs    SummaryRunRepository
	client  ReadinessClient
	logger  *slog.Logger
}

// NewSummaryService validates dependencies without issuing database or HTTP calls.
func NewSummaryService(configs RunConfigRepository, runs SummaryRunRepository, client ReadinessClient, logger *slog.Logger) (*SummaryService, error) {
	if configs == nil || runs == nil || client == nil || logger == nil {
		return nil, errors.New("summary dependencies are required")
	}
	return &SummaryService{configs: configs, runs: runs, client: client, logger: logger}, nil
}

// List returns one stable entry per source; private failures degrade one entry,
// while persistence/cancellation errors fail the response without partial data.
func (s *SummaryService) List(ctx context.Context) ([]model.ScraperSummary, error) {
	sources := []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube, model.SourceNews, model.SourceFacebook}
	items := make([]model.ScraperSummary, len(sources))
	errorsBySource := make([]error, len(sources))
	var workers sync.WaitGroup
	for index, source := range sources {
		workers.Go(func() {
			item := model.ScraperSummary{Source: source, ServiceStatus: model.ServiceUnreachable}
			cfg, err := s.configs.FindBySource(ctx, source)
			if err == nil {
				item.Config = &cfg
				item.NextRunAt = nextScheduledRun(cfg, time.Now())
			} else if !errors.Is(err, model.ErrScraperNotFound) {
				errorsBySource[index] = err
				return
			}
			page, err := s.runs.List(ctx, model.RunListOptions{Source: &source, PageNumber: 1, PageSize: 1, Sort: "requested_at", Descending: true})
			if err != nil {
				errorsBySource[index] = err
				return
			}
			if len(page.Items) > 0 {
				item.LastRun = &page.Items[0]
			}
			status, err := s.client.Readiness(ctx, source)
			if err != nil {
				s.logger.WarnContext(ctx, "scraper readiness probe failed", "source", source, "error", err)
			} else {
				item.ServiceStatus = status
			}
			items[index] = item
		})
	}
	workers.Wait()
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	for _, err := range errorsBySource {
		if err != nil {
			return nil, err
		}
	}
	return items, nil
}

// nextScheduledRun returns the next slot of an enabled source with an enabled, valid schedule; nil otherwise.
func nextScheduledRun(cfg model.ScraperConfig, now time.Time) *time.Time {
	if !cfg.IsEnabled || !cfg.Schedule.IsEnabled {
		return nil
	}
	plan, err := schedule.New(cfg.Schedule.Timezone, cfg.Schedule.AnchorTime, time.Duration(cfg.Schedule.IntervalMinutes)*time.Minute)
	if err != nil {
		return nil
	}
	next := plan.Next(now)
	return &next
}
