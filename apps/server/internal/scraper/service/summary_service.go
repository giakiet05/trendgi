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

// QueueStatusReader describes a source in the crawl queue; nil means the source runs on its schedule.
type QueueStatusReader interface {
	Status(context.Context, model.ScraperConfig) (*model.QueueStatus, error)
}

// batchQueueStatusReader is optionally implemented by QueueService to share one ListActive call across all sources.
type batchQueueStatusReader interface {
	ActiveRuns(context.Context) ([]model.ScraperRun, error)
	StatusWithActive(context.Context, model.ScraperConfig, []model.ScraperRun) (*model.QueueStatus, error)
}

type cachedReadiness struct {
	status    model.ServiceStatus
	checkedAt time.Time
}

const (
	defaultReadinessCacheTTL = 15 * time.Second
	defaultReadinessTimeout  = 1500 * time.Millisecond
)

// SummaryService assembles current configuration, readiness, and last-run metadata.
type SummaryService struct {
	configs          RunConfigRepository
	runs             SummaryRunRepository
	client           ReadinessClient
	queue            QueueStatusReader
	logger           *slog.Logger
	readinessTTL     time.Duration
	readinessTimeout time.Duration
	readinessMu      sync.Mutex
	readinessCache   map[model.Source]cachedReadiness
	now              func() time.Time
}

// NewSummaryService validates dependencies without issuing database or HTTP calls.
func NewSummaryService(configs RunConfigRepository, runs SummaryRunRepository, client ReadinessClient, logger *slog.Logger) (*SummaryService, error) {
	if configs == nil || runs == nil || client == nil || logger == nil {
		return nil, errors.New("summary dependencies are required")
	}
	return &SummaryService{
		configs:          configs,
		runs:             runs,
		client:           client,
		logger:           logger,
		readinessTTL:     defaultReadinessCacheTTL,
		readinessTimeout: defaultReadinessTimeout,
		readinessCache:   make(map[model.Source]cachedReadiness),
		now:              time.Now,
	}, nil
}

// WithQueue adds the crawl queue's status to queued sources and returns the service.
func (s *SummaryService) WithQueue(queue QueueStatusReader) *SummaryService {
	s.queue = queue
	return s
}

// WithReadinessCacheTTL overrides the readiness cache duration (0 disables caching).
func (s *SummaryService) WithReadinessCacheTTL(ttl time.Duration) *SummaryService {
	s.readinessTTL = ttl
	return s
}

// List returns one stable entry per source; private failures degrade one entry,
// while persistence/cancellation errors fail the response without partial data.
func (s *SummaryService) List(ctx context.Context) ([]model.ScraperSummary, error) {
	sources := model.Sources()
	items := make([]model.ScraperSummary, len(sources))
	errorsBySource := make([]error, len(sources))
	var (
		activeRuns []model.ScraperRun
		batchQueue batchQueueStatusReader
	)
	if bq, ok := s.queue.(batchQueueStatusReader); ok {
		var err error
		if activeRuns, err = bq.ActiveRuns(ctx); err != nil {
			return nil, err
		}
		batchQueue = bq
	}
	var workers sync.WaitGroup
	for index, source := range sources {
		workers.Go(func() {
			item := model.ScraperSummary{Source: source, ServiceStatus: model.ServiceUnreachable}
			cfg, err := s.configs.FindBySource(ctx, source)
			if err == nil {
				item.Config = &cfg
				item.NextRunAt = nextScheduledRun(cfg, s.now())
				if batchQueue != nil {
					if item.Queue, err = batchQueue.StatusWithActive(ctx, cfg, activeRuns); err != nil {
						errorsBySource[index] = err
						return
					}
				} else if s.queue != nil {
					if item.Queue, err = s.queue.Status(ctx, cfg); err != nil {
						errorsBySource[index] = err
						return
					}
				}
				if item.Queue != nil {
					item.NextRunAt = item.Queue.NextBatchAt
				}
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
			item.ServiceStatus = s.probeReadiness(ctx, source)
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

// probeReadiness returns a fresh cached status when available or probes the scraper with a short bounded timeout.
func (s *SummaryService) probeReadiness(ctx context.Context, source model.Source) model.ServiceStatus {
	now := s.now()
	if s.readinessTTL > 0 {
		s.readinessMu.Lock()
		cached, ok := s.readinessCache[source]
		s.readinessMu.Unlock()
		if ok && now.Sub(cached.checkedAt) < s.readinessTTL {
			return cached.status
		}
	}
	probeCtx := ctx
	var cancel context.CancelFunc
	if s.readinessTimeout > 0 {
		probeCtx, cancel = context.WithTimeout(ctx, s.readinessTimeout)
		defer cancel()
	}
	status, err := s.client.Readiness(probeCtx, source)
	if err != nil {
		if !errors.Is(err, context.Canceled) {
			s.logger.WarnContext(ctx, "scraper readiness probe failed", "source", source, "error", err)
		}
		status = model.ServiceUnreachable
	}
	if s.readinessTTL > 0 && ctx.Err() == nil {
		s.readinessMu.Lock()
		s.readinessCache[source] = cachedReadiness{status: status, checkedAt: s.now()}
		s.readinessMu.Unlock()
	}
	return status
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
