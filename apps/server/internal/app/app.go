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
)

// Application owns the HTTP server and its graceful shutdown lifecycle.
type Application struct {
	logger          *slog.Logger
	server          *http.Server
	shutdownTimeout time.Duration
}

// New builds an Application from validated configuration and shared dependencies.
func New(cfg config.Config, logger *slog.Logger) (*Application, error) {
	if logger == nil {
		return nil, errors.New("logger is required")
	}

	handler, err := httpserver.NewRouter(httpserver.Dependencies{
		Logger:           logger,
		ReadinessTimeout: cfg.HTTP.ReadinessTimeout,
	})
	if err != nil {
		return nil, fmt.Errorf("build HTTP router: %w", err)
	}

	return &Application{
		logger: logger,
		server: &http.Server{
			Addr:              ":" + strconv.Itoa(cfg.HTTP.Port),
			Handler:           handler,
			ReadHeaderTimeout: cfg.HTTP.ReadHeaderTimeout,
			IdleTimeout:       cfg.HTTP.IdleTimeout,
		},
		shutdownTimeout: cfg.HTTP.ShutdownTimeout,
	}, nil
}

// Run serves HTTP until the listener fails or the supplied context is canceled.
func (a *Application) Run(ctx context.Context) error {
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
