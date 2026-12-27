// Package scraper assembles scraper control services and their adapters.
package scraper

import (
	"context"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"log/slog"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	scraperrouter "github.com/giakiet05/thesis/apps/server/internal/scraper/http/router"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/remote"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// Module owns the wired scraper HTTP handlers; the application owns shared resources.
type Module struct {
	configHandler        *handler.ConfigHandler
	runtimeConfigHandler *handler.RuntimeConfigHandler
	seedChannelHandler   *handler.SeedChannelHandler
	keywordHandler       *handler.KeywordHandler
	runHandler           *handler.RunHandler
	runService           *service.RunService
	scheduleService      *service.ScheduleService
	queueService         *service.QueueService
	summaryHandler       *handler.SummaryHandler
	queueHandler         *handler.QueueHandler
}

// scheduleCheckInterval is how often stored schedules are checked for a due slot.
const scheduleCheckInterval = 30 * time.Second

// NewModule wires scraper repositories, services, and handlers from shared dependencies.
// Nil database/logger or constructor failures return an error. It performs no
// MongoDB operations and does not own or close the supplied database client.
func NewModule(database *mongo.Database, logger *slog.Logger, cfg config.ScraperConfig, publisher events.Publisher) (*Module, error) {
	if publisher == nil {
		publisher = events.Nop{}
	}
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	if logger == nil {
		return nil, errors.New("logger is required")
	}
	plainConfigs, err := scrapermongo.NewConfigRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create scraper config repository: %w", err)
	}
	configRepository := publishingConfigs{ConfigRepository: plainConfigs, events: publisher}
	configService, err := service.NewConfigService(configRepository)
	if err != nil {
		return nil, fmt.Errorf("create scraper config service: %w", err)
	}
	configHandler, err := handler.NewConfigHandler(configService, logger)
	if err != nil {
		return nil, fmt.Errorf("create scraper config handler: %w", err)
	}
	seedRepository, err := scrapermongo.NewSeedChannelRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create seed channel repository: %w", err)
	}
	seedService, err := service.NewSeedChannelService(seedRepository)
	if err != nil {
		return nil, fmt.Errorf("create seed channel service: %w", err)
	}
	seedHandler, err := handler.NewSeedChannelHandler(seedService, logger)
	if err != nil {
		return nil, fmt.Errorf("create seed channel handler: %w", err)
	}
	keywordRepository, err := scrapermongo.NewKeywordRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create keyword repository: %w", err)
	}
	keywordService, err := service.NewKeywordService(keywordRepository)
	if err != nil {
		return nil, fmt.Errorf("create keyword service: %w", err)
	}
	topicNames, err := scrapermongo.NewTopicNames(database)
	if err != nil {
		return nil, fmt.Errorf("create topic name reader: %w", err)
	}
	keywordService.WithTopicNames(topicNames).WithDefaultTTL(keywordRepository)
	keywordHandler, err := handler.NewKeywordHandler(keywordService, logger)
	if err != nil {
		return nil, fmt.Errorf("create keyword handler: %w", err)
	}
	plainRuns, err := scrapermongo.NewRunRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create run repository: %w", err)
	}
	runRepository := publishingRuns{RunRepository: plainRuns, events: publisher}
	client, err := remote.NewClient(map[model.Source]string{model.SourceThreads: cfg.ThreadsURL, model.SourceTikTok: cfg.TikTokURL, model.SourceYouTube: cfg.YouTubeURL, model.SourceNews: cfg.NewsURL, model.SourceFacebook: cfg.FacebookURL}, cfg.RequestTimeout)
	if err != nil {
		return nil, fmt.Errorf("create scraper client: %w", err)
	}
	runtimeService, err := service.NewRuntimeConfigService(client)
	if err != nil {
		return nil, fmt.Errorf("create runtime config service: %w", err)
	}
	runtimeHandler, err := handler.NewRuntimeConfigHandler(runtimeService, logger)
	if err != nil {
		return nil, fmt.Errorf("create runtime config handler: %w", err)
	}
	plainLogs, err := runlogs.NewRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create run log repository: %w", err)
	}
	runLogs := publishingLogs{Repository: plainLogs, events: publisher}
	runService, err := service.NewRunService(service.RunDependencies{Runs: runRepository, Configs: configRepository, Seeds: seedRepository, Keywords: keywordRepository, Client: client, Logger: logger, Logs: runLogs}, service.RunOptions{PollInterval: cfg.PollInterval, UnavailableTimeout: cfg.UnavailableTimeout})
	if err != nil {
		return nil, fmt.Errorf("create run service: %w", err)
	}
	scheduleService, err := service.NewScheduleService(configRepository, runRepository, runService, logger, scheduleCheckInterval)
	if err != nil {
		return nil, fmt.Errorf("create schedule service: %w", err)
	}
	queueSources, err := service.ParseQueueSources(cfg.QueueSources)
	if err != nil {
		return nil, fmt.Errorf("parse SCRAPER_QUEUE_SOURCES: %w", err)
	}
	queueRepository, err := scrapermongo.NewQueueRepository(database)
	if err != nil {
		return nil, fmt.Errorf("create crawl queue repository: %w", err)
	}
	queueService, err := service.NewQueueService(service.QueueDependencies{Configs: configRepository, Seeds: seedRepository, Keywords: keywordRepository,
		Runs: queueRuns{RunRepository: plainRuns, queue: queueRepository}, States: queueRepository, Creator: runService, Logger: logger}, queueSources, scheduleCheckInterval)
	if err != nil {
		return nil, fmt.Errorf("create crawl queue service: %w", err)
	}
	queueService.WithTikTokPace(service.TikTokPace{BatchSize: cfg.TikTokBatchSize, BatchWait: cfg.TikTokBatchWait, TargetDelay: cfg.TikTokTargetDelay})
	scheduleService.WithQueue(queueService)
	runHandler, err := handler.NewRunHandler(runService, logger)
	if err != nil {
		return nil, fmt.Errorf("create run handler: %w", err)
	}
	summaryService, err := service.NewSummaryService(configRepository, runRepository, client, logger)
	if err != nil {
		return nil, fmt.Errorf("create scraper summary service: %w", err)
	}
	summaryService.WithQueue(queueService)
	queueHandler, err := handler.NewQueueHandler(publishingQueue{QueueService: queueService, events: publisher}, logger)
	if err != nil {
		return nil, fmt.Errorf("create crawl queue handler: %w", err)
	}
	summaryHandler, err := handler.NewSummaryHandler(summaryService, logger)
	if err != nil {
		return nil, fmt.Errorf("create scraper summary handler: %w", err)
	}
	return &Module{runtimeConfigHandler: runtimeHandler, configHandler: configHandler, seedChannelHandler: seedHandler, keywordHandler: keywordHandler, runHandler: runHandler, runService: runService, scheduleService: scheduleService, queueService: queueService, summaryHandler: summaryHandler, queueHandler: queueHandler}, nil
}

// Run tracks active scraper commands and starts scheduled runs until cancellation; the app owns its lifetime.
func (m *Module) Run(ctx context.Context) {
	var loops sync.WaitGroup
	loops.Go(func() { m.runService.Run(ctx) })
	loops.Go(func() { m.scheduleService.Run(ctx) })
	loops.Go(func() { m.queueService.Run(ctx) })
	loops.Wait()
}

// RegisterRoutes attaches source-scoped endpoints to the supplied scraper group.
// Nil groups or incomplete modules fail before registering any endpoint.
func (m *Module) RegisterRoutes(scrapers *gin.RouterGroup) error {
	if scrapers == nil {
		return errors.New("scraper route group is required")
	}
	if m == nil || m.runtimeConfigHandler == nil || m.configHandler == nil || m.seedChannelHandler == nil || m.keywordHandler == nil || m.runHandler == nil || m.summaryHandler == nil || m.queueHandler == nil {
		return errors.New("scraper module is not initialized")
	}
	sourceRoutes := scrapers.Group("/:source")
	if err := scraperrouter.RegisterRuntimeConfigRoutes(sourceRoutes, m.runtimeConfigHandler); err != nil {
		return fmt.Errorf("register runtime config route: %w", err)
	}
	if err := scraperrouter.RegisterSummaryRoutes(scrapers, m.summaryHandler); err != nil {
		return err
	}
	if err := scraperrouter.RegisterQueueRoutes(sourceRoutes, m.queueHandler); err != nil {
		return fmt.Errorf("register crawl queue routes: %w", err)
	}
	if err := scraperrouter.RegisterConfigRoutes(sourceRoutes, m.configHandler); err != nil {
		return fmt.Errorf("register scraper config routes: %w", err)
	}
	if err := scraperrouter.RegisterSeedChannelRoutes(sourceRoutes, m.seedChannelHandler); err != nil {
		return fmt.Errorf("register seed channel routes: %w", err)
	}
	if err := scraperrouter.RegisterKeywordRoutes(sourceRoutes, m.keywordHandler); err != nil {
		return fmt.Errorf("register keyword routes: %w", err)
	}
	return scraperrouter.RegisterRunRoutes(scrapers, m.runHandler)
}

// queueRuns combines the active-run reader with the crawl queue's settlement bookkeeping.
type queueRuns struct {
	*scrapermongo.RunRepository
	queue *scrapermongo.QueueRepository
}

// Unsettled returns finished runs whose targets the queue has not rescheduled yet.
func (r queueRuns) Unsettled(ctx context.Context, source model.Source, since time.Time) ([]model.ScraperRun, error) {
	return r.queue.Unsettled(ctx, source, since)
}

// FinishedSince returns the runs of a source finished since a time, to count their searches.
func (r queueRuns) FinishedSince(ctx context.Context, source model.Source, since time.Time) ([]model.ScraperRun, error) {
	return r.queue.FinishedSince(ctx, source, since)
}

// MarkSettled records that the queue rescheduled a run's targets.
func (r queueRuns) MarkSettled(ctx context.Context, runID string, at time.Time) error {
	return r.queue.MarkSettled(ctx, runID, at)
}
