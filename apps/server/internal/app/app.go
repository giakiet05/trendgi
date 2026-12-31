// Package app wires server dependencies and manages the application lifecycle.
package app

import (
	"context"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/overview"
	"log/slog"
	"net/http"
	"strconv"
	"sync"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/analytics"
	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/giakiet05/thesis/apps/server/internal/backup"
	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/infrastructure/mongodb"
	"github.com/giakiet05/thesis/apps/server/internal/notify"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline"
	"github.com/giakiet05/thesis/apps/server/internal/proposal"
	"github.com/giakiet05/thesis/apps/server/internal/publication"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	"github.com/giakiet05/thesis/apps/server/internal/scraper"
)

// Application owns HTTP serving, scraper tracking, and shared resource shutdown.
type Application struct {
	logger          *slog.Logger
	server          *http.Server
	mongoDB         *mongodb.Client
	cache           *apicache.Manager
	shutdownTimeout time.Duration
	scrapers        *scraper.Module
	pipeline        *pipeline.Module
	backup          *backup.Module
	proposals       *proposal.Module
	notifications   *notify.Module
}

// eventHeartbeat is how often an idle event stream sends a comment line.
const eventHeartbeat = 15 * time.Second

// New builds an Application from validated configuration and shared dependencies.
func New(cfg config.Config, logger *slog.Logger) (*Application, error) {
	if logger == nil {
		return nil, errors.New("logger is required")
	}

	mongoClient, err := mongodb.Connect(mongodb.Config{
		URI:              cfg.MongoDB.URI,
		Database:         cfg.MongoDB.Database,
		ConnectTimeout:   cfg.MongoDB.ConnectTimeout,
		OperationTimeout: cfg.MongoDB.OperationTimeout,
		MaxPoolSize:      cfg.MongoDB.MaxPoolSize,
	})
	if err != nil {
		return nil, fmt.Errorf("connect MongoDB: %w", err)
	}

	var cacheStore apicache.Store
	if cfg.RedisURL != "" {
		store, err := apicache.Open(cfg.RedisURL)
		if err != nil {
			return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, err)
		}
		cacheStore = store
	}
	cache := apicache.New(cacheStore, logger)
	buildOK := false
	defer func() {
		if !buildOK {
			if err := cache.Close(); err != nil {
				logger.Warn("close API cache after build failure", "error", err)
			}
		}
	}()
	hub := events.NewHub(logger)
	publisher := cachePublisher{cache: cache, next: hub}
	scraperModule, err := scraper.NewModule(mongoClient.Database(), logger, cfg.Scrapers, publisher)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build scraper module: %w", err))
	}

	pipelineModule, err := pipeline.NewModule(mongoClient.Database(), logger, cfg.Processor, cfg.Processing, cfg.Scrapers, cfg.Mode == config.ModeDev, publisher)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build pipeline module: %w", err))
	}
	pipelineModule.SetBacktestEnabled(cfg.BacktestEnabled)

	analyticsHandler, err := analytics.NewModule(mongoClient.Database(), logger, cfg.Mode == config.ModeDev)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build analytics module: %w", err))
	}
	analyticsHandler.SetBacktestEnabled(cfg.BacktestEnabled)

	analyticsHandler.ConfigureCache(cache, hub)
	pipelineModule.SetAPICache(cache)
	if cfg.Backup.URL == "" {
		cfg.Backup = config.DefaultBackupConfig()
	}
	backupModule, err := backup.NewModule(mongoClient.Database(), logger, cfg.Backup, publisher)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build backup module: %w", err))
	}

	notifyModule, err := notify.NewModule(mongoClient.Database(), logger, cfg.Notify, hub)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build notification module: %w", err))
	}
	pipelineModule.SetReportLimits(cfg.Notify.ProcessorMemoryLimitMB, cfg.Notify.MemoryAlertThresholdPercent)
	pipelineModule.SetRunNotifier(func(ctx context.Context, runID string) (any, error) {
		return notifyModule.Service().NotifyPipelineRun(ctx, runID)
	})

	proposalModule, err := proposal.NewModule(mongoClient.Database(), logger, hub, notifyModule.Service())
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build keyword proposal module: %w", err))
	}

	router, err := httpserver.NewRouter(httpserver.Dependencies{
		Logger:           logger,
		ReadinessTimeout: cfg.HTTP.ReadinessTimeout,
		ReadinessChecks:  []httpserver.ReadinessChecker{mongoClient},
	})
	if err != nil {
		return nil, closeMongoAfterBuildFailure(
			mongoClient,
			cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("build HTTP router: %w", err),
		)
	}
	authModule, err := auth.NewModule(mongoClient.Database(), cfg.Auth, logger)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("build auth module: %w", err))
	}
	// Every dashboard route sits behind the access check (plan v0.8 3.15, ADR-0030); sign-in routes do not.
	api := router.Group("/api/v1/admin", authModule.Middleware())
	authModule.RegisterRoutes(router.Group("/api/v1/auth"), api.Group("/system/access"))
	httpserver.RegisterSystemRoutes(api.Group("/system"), httpserver.SystemInfo{
		Mode:            string(cfg.Mode),
		BacktestEnabled: cfg.BacktestEnabled,
		Version:         cfg.Version,
	})
	// Change notices for dashboards (v0.6 round 2, ADR-0022); the heartbeat keeps proxies from closing idle streams.
	api.GET("/events", hub.Handler(eventHeartbeat))
	overviewRepository, err := overview.NewRepository(mongoClient.Database())
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("build overview repository: %w", err))
	}
	overviewHandler, err := overview.NewHandler(overviewRepository, logger)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("build overview handler: %w", err))
	}
	api.GET("/overview", overviewHandler.Get)
	if err := scraperModule.RegisterRoutes(api.Group("/scrapers")); err != nil {
		return nil, closeMongoAfterBuildFailure(
			mongoClient,
			cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register scraper module routes: %w", err),
		)
	}

	if err := pipelineModule.RegisterRoutes(api.Group("/pipeline")); err != nil {
		return nil, closeMongoAfterBuildFailure(
			mongoClient,
			cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register pipeline module routes: %w", err),
		)
	}
	runLogRepository, err := runlogs.NewRepository(mongoClient.Database())
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("build run log repository: %w", err))
	}
	runLogHandler, err := runlogs.NewHandler(runLogRepository, logger)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("build run log handler: %w", err))
	}
	if err := runlogs.RegisterRoutes(api.Group("/pipeline"), api.Group("/scrapers"), runLogHandler); err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, fmt.Errorf("register run log routes: %w", err))
	}
	if err := analyticsHandler.RegisterRoutes(api.Group("/analytics")); err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register analytics routes: %w", err))
	}
	// Public site Trend Gì (ADR-0046): admin publication routes behind auth, public read-only routes without.
	publicationHandler, err := newPublicationHandler(mongoClient, logger, cfg.Mode == config.ModeDev)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, err)
	}
	publicationHandler.ConfigureCache(cache)
	publicationHandler.RegisterAdminRoutes(api.Group("/publication"))
	publicationHandler.RegisterPublicRoutes(router.Group("/api/public/v1"))
	if err := proposalModule.RegisterRoutes(api.Group("/keyword-proposals")); err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register keyword proposal routes: %w", err))
	}

	// Backup and restore (plan v0.8 section 3.14): GET routes are for viewers, changes for admins (section 3.15).
	if err := backupModule.RegisterRoutes(api.Group("/backup")); err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register backup routes: %w", err))
	}

	// Operational notifications over SMTP email and Telegram (plan v0.9 section 3.16).
	if err := notifyModule.RegisterRoutes(api.Group("/notifications")); err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register notification routes: %w", err))
	}

	buildOK = true
	return &Application{
		cache:         cache,
		backup:        backupModule,
		proposals:     proposalModule,
		notifications: notifyModule,
		logger:        logger,
		mongoDB:       mongoClient,
		scrapers:      scraperModule,
		pipeline:      pipelineModule,
		server: &http.Server{
			Addr:              ":" + strconv.Itoa(cfg.HTTP.Port),
			Handler:           router,
			ReadHeaderTimeout: cfg.HTTP.ReadHeaderTimeout,
			IdleTimeout:       cfg.HTTP.IdleTimeout,
		},
		shutdownTimeout: cfg.HTTP.ShutdownTimeout,
	}, nil
}

// Run serves HTTP until the listener fails or the supplied context is canceled.
func (a *Application) Run(ctx context.Context) (runErr error) {

	defer func() {
		disconnectCtx, cancel := context.WithTimeout(context.Background(), a.shutdownTimeout)
		defer cancel()

		if a.cache != nil {
			if err := a.cache.Close(); err != nil {
				runErr = errors.Join(runErr, err)
			}
		}
		if err := a.mongoDB.Disconnect(disconnectCtx); err != nil {
			runErr = errors.Join(runErr, fmt.Errorf("close MongoDB: %w", err))
		}
	}()

	serverErrors := make(chan error, 1)
	trackerCtx, stopTracker := context.WithCancel(ctx)
	trackerDone := make(chan struct{})
	go func() {
		defer close(trackerDone)
		var trackers sync.WaitGroup
		if a.scrapers != nil {
			trackers.Go(func() { a.scrapers.Run(trackerCtx) })
		}
		if a.pipeline != nil {
			trackers.Go(func() { a.pipeline.Run(trackerCtx) })
		}
		if a.backup != nil {
			trackers.Go(func() { a.backup.Run(trackerCtx) })
		}
		if a.proposals != nil {
			trackers.Go(func() { a.proposals.Run(trackerCtx) })
		}
		if a.notifications != nil {
			trackers.Go(func() { a.notifications.Run(trackerCtx) })
		}
		trackers.Wait()
	}()
	defer func() { stopTracker(); <-trackerDone }()

	go func() {
		a.logger.Info("HTTP server started", "address", a.server.Addr)
		serverErrors <- a.server.ListenAndServe()
	}()

	select {
	case err := <-serverErrors:
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return fmt.Errorf("serve HTTP: %w", err)

	case <-ctx.Done():
		a.logger.Info("HTTP server is shutting down")

		// The parent context is already canceled, so shutdown needs its own deadline.
		shutdownCtx, cancel := context.WithTimeout(context.Background(), a.shutdownTimeout)
		defer cancel()

		if err := a.server.Shutdown(shutdownCtx); err != nil {
			return fmt.Errorf("shut down HTTP server: %w", err)
		}

		err := <-serverErrors
		if err != nil && !errors.Is(err, http.ErrServerClosed) {
			return fmt.Errorf("serve HTTP during shutdown: %w", err)
		}

		return nil
	}
}

// closeMongoAfterBuildFailure releases the client and preserves both failures.
func closeMongoAfterBuildFailure(
	client *mongodb.Client,
	timeout time.Duration,
	buildErr error,
) error {
	ctx, cancel := context.WithTimeout(context.Background(), timeout)
	defer cancel()

	if err := client.Disconnect(ctx); err != nil {
		return errors.Join(buildErr, fmt.Errorf("close MongoDB after build failure: %w", err))
	}

	return buildErr
}

// newPublicationHandler builds the public site module over the application database.
//
// @returns a wrapped error naming the part that could not be built.
func newPublicationHandler(client *mongodb.Client, logger *slog.Logger, devMode bool) (*publication.Handler, error) {
	store, err := publication.NewMongoStore(client.Database())
	if err != nil {
		return nil, fmt.Errorf("build publication store: %w", err)
	}
	service, err := publication.NewService(store, logger)
	if err != nil {
		return nil, fmt.Errorf("build publication service: %w", err)
	}
	handler, err := publication.NewHandler(service, logger)
	if err != nil {
		return nil, fmt.Errorf("build publication handler: %w", err)
	}
	handler.SetDevMode(devMode)
	handler.SetCommunity(publication.NewCommunityService(client.Database(), logger))
	return handler, nil
}

// cachePublisher invalidates API reads before modules announce committed changes to browsers.
type cachePublisher struct {
	cache *apicache.Manager
	next  events.Publisher
}

// Publish fences cached reads before forwarding change notices; stream log events do not invalidate data.
func (p cachePublisher) Publish(event events.Event) {
	if event.Type != events.TypeRunLog {
		p.cache.Invalidate()
	}
	p.next.Publish(event)
}
