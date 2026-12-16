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
		Schedule: schedules, IngestDefaults: IngestDefaults(processor.IngestSchedule), DevTools: devTools, Events: publisher})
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

// Run reconciles active pipeline runs and starts scheduled INGEST runs while the stored schedule is enabled, until ctx is cancelled.
func (m *Module) Run(ctx context.Context) {
	var loops sync.WaitGroup
	loops.Go(func() { m.service.Run(ctx) })
	loops.Go(func() { m.service.RunIngestSchedule(ctx, scheduleCheckInterval) })
	loops.Go(func() { watchRunLogs(ctx, m.runs, m.logs, m.events, m.logger, logWatchInterval) })
	loops.Wait()
}

// IngestDefaults converts the PIPELINE_INGEST_* seed into the schedule stored on first read.
func IngestDefaults(seed config.IngestScheduleSeed) model.IngestSchedule {
	return model.IngestSchedule{Enabled: seed.Enabled, AnchorTime: seed.AnchorTime, IntervalMinutes: seed.IntervalMinutes, Timezone: seed.Timezone}
}

// ProcessingParameters converts configuration into the worker parameter snapshot; nil when Processing is disabled.
func ProcessingParameters(cfg config.ProcessingConfig) *model.ProcessingParameters {
	if !cfg.Enabled {
		return nil
	}
	score := func(key string) *float64 {
		if value, ok := cfg.Score[key]; ok {
			return &value
		}
		return nil
	}
	hours := func(value time.Duration) int64 { return int64(value / time.Hour) }
	valleyCarve := cfg.ValleyCarve
	return &model.ProcessingParameters{
		MaxItemAgeHours: hours(cfg.MaxItemAge), ClusterWindowHours: hours(cfg.ClusterWindow), TrendWindowHours: hours(cfg.TrendWindow),
		BaselineWindows: cfg.BaselineWindows, CoverageStart: cfg.CoverageStart, MinClusterSize: cfg.MinClusterSize,
		MinSamples: cfg.MinSamples, UMAPNeighbors: cfg.UMAPNeighbors, UMAPComponents: cfg.UMAPComponents, Seed: cfg.Seed,
		TopicMatchThreshold: cfg.TopicMatchThreshold, TopicMatchMode: cfg.TopicMatchMode,
		TopicMatchMinOverlap: cfg.TopicMatchMinOverlap, TopicMatchMinTopicShare: cfg.TopicMatchMinTopicShare,
		TopicJoinMinOverlap: cfg.TopicJoinMinOverlap, TopicJoinMinCos: cfg.TopicJoinMinCos,
		TopicJoinMinLexCos: cfg.TopicJoinMinLexCos, TopicGuardMinItems: cfg.TopicGuardMinItems,
		TopicGuardMinShare: cfg.TopicGuardMinShare, TopicGuardTrendMinItems: cfg.TopicGuardTrendMinItems,
		TopicGuardDropRemnantBelow: cfg.TopicGuardDropRemnantBelow, QueryRelevanceMin: cfg.QueryRelevanceMin,
		EmbeddingProfile: cfg.EmbeddingProfile, KeywordReviewMode: cfg.KeywordReviewMode,
		ComposeRecipe: cfg.ComposeRecipe, ClusteringMethod: cfg.ClusteringMethod, Reduction: cfg.Reduction,
		BurstMode: cfg.BurstMode, BurstAlpha: cfg.BurstAlpha, BurstWindowHours: cfg.BurstWindowHours,
		SourceMaxShare: cfg.SourceMaxShare, ValleyCarve: &valleyCarve,
		Score: model.ScoreParameters{NStar: score("n_star"), KB: score("k_b"), KV: score("k_v"), Rho: score("rho"),
			WB: score("w_b"), WV: score("w_v"), WS: score("w_s"), KE: score("k_e"), WC: score("w_c"), WE: score("w_e")},
		Lifecycle: model.LifecycleParameters{MinItemsEnoughData: cfg.MinItemsEnoughData, MinChannelsSpread: cfg.MinChannelsSpread,
			ChangeRatio: cfg.ChangeRatio, StableObservations: cfg.StableObservations, FallingWindowsToEnd: cfg.FallingWindowsToEnd,
			Mode: cfg.LifecycleV2.Mode, DipRatio: cfg.LifecycleV2.DipRatio, RiseRatio: cfg.LifecycleV2.RiseRatio,
			EndFactor: cfg.LifecycleV2.EndFactor, EndPeakFraction: cfg.LifecycleV2.EndPeakFraction,
			EndConfirmRuns: cfg.LifecycleV2.EndConfirmRuns,
			CandidateMaxHours: cfg.LifecycleV2.CandidateMaxHours, ReviveDays: cfg.LifecycleV2.ReviveDays,
			ShareEMAAlpha: cfg.LifecycleV2.ShareEMAAlpha, MinActiveDwellHours: cfg.LifecycleV2.MinActiveDwellHours,
			MinFallingHours: cfg.LifecycleV2.MinFallingHours, WaveCooldownHours: cfg.LifecycleV2.WaveCooldownHours,
			WaveMinPeakFraction: cfg.LifecycleV2.WaveMinPeakFraction},
		Detection: &model.DetectionParameters{ZThreshold: cfg.Detection.ZThreshold, MinItems: cfg.Detection.MinItems,
			MinChannels: cfg.Detection.MinChannels, BaselineDays: cfg.Detection.BaselineDays,
			MinBaselineTotal: cfg.Detection.MinBaselineTotal, BaselineMode: cfg.Detection.BaselineMode,
			GeneralScope: cfg.Detection.GeneralScope, GeneralZThreshold: cfg.Detection.GeneralZThreshold,
			GeneralEndAnalyses: cfg.Detection.GeneralEndAnalyses, ContainerRule: cfg.Detection.ContainerRule,
			ContainerMinProbability: cfg.Detection.ContainerMinProbability, ContainerMinStreak: cfg.Detection.ContainerMinStreak,
			SustainedEventMinItems24h: cfg.Detection.SustainedEventMinItems24h,
			SustainedEventMinChannels24h: cfg.Detection.SustainedEventMinChannels24h,
			SingleSourceDominance: cfg.Detection.SingleSourceDominance,
			SingleSourceMinChannels: cfg.Detection.SingleSourceMinChannels,
			SingleSourceZBonus: cfg.Detection.SingleSourceZBonus,
			NewsDominantShare: cfg.Detection.NewsDominantShare,
			NewsDominantMinSocialItems: cfg.Detection.NewsDominantMinSocialItems,
			NewsDominantZBonus: cfg.Detection.NewsDominantZBonus},
	}
}

// SetAPICache migrates expensive API summary reads to the shared cache without changing worker execution.
func (m *Module) SetAPICache(cache *apicache.Manager) { m.service.SetAPICache(cache) }
