// Package pipeline wires Backend-orchestrated pipeline runs and Processor data reads.
package pipeline

import (
	"context"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	pipelinehttp "github.com/giakiet05/thesis/apps/server/internal/pipeline/http"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	pipelinemongo "github.com/giakiet05/thesis/apps/server/internal/pipeline/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/remote"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/service"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Module owns the wired handler and run tracker; the application owns the database client.
type Module struct {
	handler *pipelinehttp.Handler
	service *service.Service
	runs    *pipelinemongo.RunRepository
	logs    *runlogs.Repository
	events  events.Publisher
	logger  *slog.Logger
}

// scheduleCheckInterval is how often the INGEST schedule is checked for a due slot.
const scheduleCheckInterval = 30 * time.Second

// detailExpiryInterval is how often the detail of live runs older than the retention period is deleted.
const detailExpiryInterval = time.Hour

// logWatchInterval is how often active runs are checked for new log lines (the Processor batches lines every 2 s).
const logWatchInterval = 2 * time.Second

// NewModule wires repositories, the worker client, the service and the handler without I/O.
func NewModule(database *mongo.Database, logger *slog.Logger, processor config.ProcessorConfig, processing config.ProcessingConfig, tracker config.ScraperConfig, devMode bool, publisher events.Publisher) (*Module, error) {
	if database == nil || logger == nil {
		return nil, errors.New("MongoDB database and logger are required")
	}
	if publisher == nil {
		publisher = events.Nop{}
	}
	runs, err := pipelinemongo.NewRunRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create pipeline run repository: %w", err)
	}
	documents, err := pipelinemongo.NewDocumentRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create document repository: %w", err)
	}
	resets, err := pipelinemongo.NewOffsetResetRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create offset reset repository: %w", err)
	}
	backtests, err := pipelinemongo.NewBacktestRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create backtest repository: %w", err)
	}
	configs, err := pipelinemongo.NewConfigRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create processing config repository: %w", err)
	}
	schedules, err := pipelinemongo.NewScheduleRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create ingest schedule repository: %w", err)
	}
	devTools, err := pipelinemongo.NewDevToolsRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create dev tools repository: %w", err)
	}
	sources, err := pipelinemongo.NewSourceHealthRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create source health repository: %w", err)
	}
	details, err := pipelinemongo.NewRunDetailRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create run detail repository: %w", err)
	}
	logs, err := runlogs.NewRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create run log repository: %w", err)
	}
	worker, err := remote.NewWorkerClient(processor.URL, processor.RequestTimeout)
	if err != nil {
		return nil, fmt.Errorf("create processor worker client: %w", err)
	}
	svc, err := service.New(publishingRuns{RunRepository: runs, events: publisher}, documents, worker, logger, service.Options{PollInterval: tracker.PollInterval,
		UnavailableTimeout: tracker.UnavailableTimeout, Processing: ProcessingParameters(processing), Resets: resets, Backtests: publishingBacktests{BacktestRepository: backtests, events: publisher}, Config: configs,
		Schedule: schedules, IngestDefaults: IngestDefaults(processor.IngestSchedule), DevTools: devTools, Events: publisher, Sources: sources, Details: details})
	if err != nil {
		return nil, fmt.Errorf("create pipeline service: %w", err)
	}
	handler, err := pipelinehttp.NewHandler(svc, logger)
	if err != nil {
		return nil, fmt.Errorf("create pipeline handler: %w", err)
	}
	return &Module{handler: handler.WithDevMode(devMode), service: svc, runs: runs, logs: logs, events: publisher, logger: logger}, nil
}

// RegisterRoutes attaches the endpoints to the supplied `/pipeline` group.
func (m *Module) RegisterRoutes(group *gin.RouterGroup) error {
	if m == nil || m.handler == nil {
		return errors.New("pipeline module is not initialized")
	}
	return pipelinehttp.RegisterRoutes(group, m.handler)
}

// SetBacktestEnabled controls whether admin backtest routes are exposed independently of dev mode.
func (m *Module) SetBacktestEnabled(enabled bool) {
	if m != nil && m.handler != nil {
		m.handler.WithBacktestEnabled(enabled)
	}
}

// SetReportLimits configures the processor RAM ceiling and warning threshold used in run reports.
func (m *Module) SetReportLimits(memoryLimitMB int64, thresholdPct int) {
	if m != nil && m.handler != nil {
		m.handler.WithReportLimits(memoryLimitMB, thresholdPct)
	}
}

// SetRunNotifier attaches the manual resend callback for `POST /api/v1/admin/pipeline/runs/:run_id/notify`.
func (m *Module) SetRunNotifier(fn func(context.Context, string) (any, error)) {
	if m != nil && m.handler != nil {
		m.handler.WithRunNotifier(fn)
	}
}

// Run reconciles active pipeline runs and starts scheduled INGEST runs while the stored schedule is enabled, until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	var loops sync.WaitGroup
	loops.Go(func() { m.service.Run(ctx) })
	loops.Go(func() { m.service.RunIngestSchedule(ctx, scheduleCheckInterval) })
	loops.Go(func() { m.service.RunDetailExpiry(ctx, detailExpiryInterval) })
	loops.Go(func() { watchRunLogs(ctx, m.runs, m.logs, m.events, m.logger, logWatchInterval) })
	loops.Wait()
}

// IngestDefaults converts the PIPELINE_INGEST_* seed into the schedule stored on first read.
func IngestDefaults(seed config.IngestScheduleSeed) model.IngestSchedule {
	return model.IngestSchedule{Enabled: seed.Enabled, AnchorTime: seed.AnchorTime, IntervalMinutes: seed.IntervalMinutes, Timezone: seed.Timezone}
}

// ProcessingParameters returns the parameters that seed the stored configuration; nil when Processing is disabled.
func ProcessingParameters(cfg config.ProcessingConfig) *model.ProcessingParameters {
	if !cfg.Enabled {
		return nil
	}
	defaults := cfg.Defaults
	return &defaults
}

// SetAPICache migrates expensive API summary reads to the shared cache without changing worker execution.
func (m *Module) SetAPICache(cache *apicache.Manager) { m.service.SetAPICache(cache) }
