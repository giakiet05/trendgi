// Package app wires server dependencies and manages the application lifecycle.
package app

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"strconv"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	"github.com/giakiet05/thesis/apps/server/internal/infrastructure/mongodb"
	"github.com/giakiet05/thesis/apps/server/internal/scraper"
	scraperhttp "github.com/giakiet05/thesis/apps/server/internal/scraper/http"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
)

// Application owns the HTTP server and its graceful shutdown lifecycle.
type Application struct {
	logger          *slog.Logger
	server          *http.Server
	mongoDB         *mongodb.Client
	shutdownTimeout time.Duration
}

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

	configRepository, err := scrapermongo.NewConfigRepository(mongoClient.Database())
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, err)
	}
	configService, err := scraper.NewConfigService(configRepository)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, err)
	}
	configHandler, err := scraperhttp.NewConfigHandler(configService, logger)
	if err != nil {
		return nil, closeMongoAfterBuildFailure(mongoClient, cfg.HTTP.ShutdownTimeout, err)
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
	if err := scraperhttp.RegisterRoutes(router.Group("/api/v1"), configHandler); err != nil {
		return nil, closeMongoAfterBuildFailure(
			mongoClient,
			cfg.HTTP.ShutdownTimeout,
			fmt.Errorf("register scraper config routes: %w", err),
		)
	}

	return &Application{
		logger:  logger,
		mongoDB: mongoClient,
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

		if err := a.mongoDB.Disconnect(disconnectCtx); err != nil {
			runErr = errors.Join(runErr, fmt.Errorf("close MongoDB: %w", err))
		}
	}()

	serverErrors := make(chan error, 1)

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
