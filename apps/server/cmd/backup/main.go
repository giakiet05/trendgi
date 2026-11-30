// Command backup worker runs the backup service: it backs up MongoDB and media to an rclone remote and
// restores them on request, executing jobs the server dispatches (plan v0.8 section 3.14, ADR-0031).
package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/backupworker"
	"github.com/giakiet05/thesis/apps/server/internal/infrastructure/mongodb"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
)

// main exits with the status of run.
func main() {
	os.Exit(run())
}

// run loads configuration, serves the private API and shuts down on SIGINT or SIGTERM.
// It returns zero after a graceful shutdown and one after a startup or runtime error.
func run() int {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	slog.SetDefault(logger)
	cfg, err := backupworker.LoadConfig(os.LookupEnv)
	if err != nil {
		logger.Error("failed to load configuration", "error", err)
		return 1
	}
	if err := serve(cfg, logger); err != nil {
		logger.Error("backup worker stopped with an error", "error", err)
		return 1
	}
	logger.Info("backup worker stopped")
	return 0
}

// serve wires the executor and blocks until a signal arrives or the listener fails.
func serve(cfg backupworker.Config, logger *slog.Logger) error {
	client, err := mongodb.Connect(mongodb.Config{URI: cfg.MongoURI, Database: cfg.Database, ConnectTimeout: 10 * time.Second,
		OperationTimeout: 30 * time.Second, MaxPoolSize: 5})
	if err != nil {
		return fmt.Errorf("connect MongoDB: %w", err)
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := client.Disconnect(ctx); err != nil {
			logger.Warn("close MongoDB failed", "error", err)
		}
	}()
	logs, err := runlogs.NewRepository(client.Database())
	if err != nil {
		return fmt.Errorf("create run log repository: %w", err)
	}
	store, err := backupworker.NewMongoStore(client.Database())
	if err != nil {
		return fmt.Errorf("create store: %w", err)
	}
	sink := backupworker.NewRunLogSink(logs, logger)
	steps, err := backupworker.NewSteps(cfg, backupworker.ExecRunner{}, store, sink)
	if err != nil {
		return fmt.Errorf("create steps: %w", err)
	}
	executor := backupworker.NewExecutor(steps, sink, cfg.StepTimeout)
	drive, err := backupworker.NewDrive(cfg.RcloneConfig, cfg.Remote, backupworker.ExecRunner{})
	if err != nil {
		return fmt.Errorf("create drive manager: %w", err)
	}
	server := &http.Server{Addr: ":" + strconv.Itoa(cfg.Port), Handler: backupworker.NewAPI(executor, steps, drive, logger).Handler(),
		ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second}

	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	failed := make(chan error, 1)
	go func() {
		logger.Info("backup worker started", "address", server.Addr, "remote", cfg.Remote, "media", cfg.MediaRemote+cfg.MediaBucket)
		failed <- server.ListenAndServe()
	}()
	select {
	case err := <-failed:
		executor.Shutdown()
		if errors.Is(err, http.ErrServerClosed) {
			return nil
		}
		return fmt.Errorf("serve HTTP: %w", err)
	case <-ctx.Done():
	}
	shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	shutdownErr := server.Shutdown(shutdownCtx)
	// A running step is interrupted; the server sees the job vanish and marks the run failed.
	executor.Shutdown()
	if shutdownErr != nil {
		return fmt.Errorf("shut down HTTP server: %w", shutdownErr)
	}
	return nil
}
