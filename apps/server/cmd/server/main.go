package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"syscall"

	"github.com/giakiet05/thesis/apps/server/internal/app"
	"github.com/giakiet05/thesis/apps/server/internal/config"
)

// main exits the process with the status returned by run.
func main() {
	os.Exit(run())
}

// run loads configuration, builds the application, and waits for shutdown.
// It returns zero after a graceful shutdown and one after a startup or runtime error.
func run() int {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	slog.SetDefault(logger)

	cfg, err := config.Load()
	if err != nil {
		logger.Error("failed to load configuration", "error", err)
		return 1
	}

	application, err := app.New(cfg, logger)
	if err != nil {
		logger.Error("failed to build application", "error", err)
		return 1
	}

	ctx, stop := signal.NotifyContext(
		context.Background(),
		syscall.SIGINT,
		syscall.SIGTERM,
	)
	defer stop()

	if err := application.Run(ctx); err != nil {
		logger.Error("application stopped with an error", "error", err)
		return 1
	}

	logger.Info("application stopped")
	return 0
}
