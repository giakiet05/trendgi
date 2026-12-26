// Command bootstrap creates the implemented scraper-control indexes explicitly.
package main

import (
	"context"
	"log/slog"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/analytics"
	"github.com/giakiet05/thesis/apps/server/internal/auth"
	"github.com/giakiet05/thesis/apps/server/internal/backup"
	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/infrastructure/mongodb"
	pipelinemongo "github.com/giakiet05/thesis/apps/server/internal/pipeline/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/publication"
	"github.com/giakiet05/thesis/apps/server/internal/runlogs"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"github.com/giakiet05/thesis/apps/server/internal/topicmigration"
)

// main exits after creating indexes or reporting a bootstrap failure.
func main() {
	os.Exit(run())
}

// run loads server environment, ensures indexes and creates missing scraper configurations; it never
// seeds seeds, keywords or runs, and never modifies an existing configuration.
// Opt-in offline migrations: MIGRATE_RUN_CONTROL_INDEX=1, MIGRATE_PIPELINE_STEP_NAMES=1 and MIGRATE_TOPIC_MODEL, which
// is `dry-run` to report only or `apply` to archive the topics and trends of the previous pipeline.
func run() (exitCode int) {
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	cfg, err := config.Load()
	if err != nil {
		logger.Error("failed to load bootstrap configuration", "error", err)
		return 1
	}
	client, err := mongodb.Connect(mongodb.Config{
		URI: cfg.MongoDB.URI, Database: cfg.MongoDB.Database,
		ConnectTimeout: cfg.MongoDB.ConnectTimeout, OperationTimeout: cfg.MongoDB.OperationTimeout,
		MaxPoolSize: cfg.MongoDB.MaxPoolSize,
	})
	if err != nil {
		logger.Error("failed to create bootstrap MongoDB client", "error", err)
		return 1
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), cfg.HTTP.ShutdownTimeout)
		defer cancel()
		if err := client.Disconnect(ctx); err != nil {
			logger.Error("failed to disconnect bootstrap MongoDB client", "error", err)
			exitCode = 1
		}
	}()
	signalCtx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	ctx, cancel := context.WithTimeout(signalCtx, cfg.MongoDB.OperationTimeout)
	defer cancel()
	if err := scrapermongo.EnsureSeedChannelIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap seed channel indexes", "error", err)
		return 1
	}
	if err := scrapermongo.EnsureKeywordIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap keyword indexes", "error", err)
		return 1
	}
	if err := scrapermongo.EnsureQueueIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap crawl queue indexes", "error", err)
		return 1
	}
	ensureRuns := scrapermongo.EnsureRunIndexes
	if os.Getenv("MIGRATE_RUN_CONTROL_INDEX") == "1" {
		ensureRuns = scrapermongo.MigrateRunControlIndex
	}
	if err := ensureRuns(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap run indexes", "error", err)
		return 1
	}
	created, err := scrapermongo.EnsureDefaultConfigs(ctx, client.Database(), time.Now().UTC())
	if err != nil {
		logger.Error("failed to bootstrap default scraper configurations", "error", err)
		return 1
	}
	if len(created) > 0 {
		logger.Info("default scraper configurations created", "sources", created)
	}
	if err := pipelinemongo.EnsureRunIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap pipeline run indexes", "error", err)
		return 1
	}
	if err := pipelinemongo.EnsureOffsetResetIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap offset reset indexes", "error", err)
		return 1
	}
	if err := pipelinemongo.EnsureBacktestIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap backtest indexes", "error", err)
		return 1
	}
	if err := analytics.EnsureIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap manual action indexes", "error", err)
		return 1
	}
	if err := pipelinemongo.EnsureConfigIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap processing config indexes", "error", err)
		return 1
	}
	if err := publication.EnsureIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to create publication indexes", "error", err)
		return 1
	}
	if err := backup.EnsureIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to create backup indexes", "error", err)
		return 1
	}
	if err := runlogs.EnsureIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap run log indexes", "error", err)
		return 1
	}
	if err := auth.EnsureIndexes(ctx, client.Database()); err != nil {
		logger.Error("failed to bootstrap auth indexes", "error", err)
		return 1
	}
	if os.Getenv("MIGRATE_PIPELINE_STEP_NAMES") == "1" {
		renamed, err := pipelinemongo.MigrateStepNames(ctx, client.Database())
		if err != nil {
			logger.Error("failed to migrate pipeline step names", "error", err)
			return 1
		}
		logger.Info("pipeline step names migrated", "from", "INGEST", "to", "STORE_OBSERVATIONS", "runs_modified", renamed)
	}
	if mode := os.Getenv("MIGRATE_TOPIC_MODEL"); mode != "" {
		if mode != "dry-run" && mode != "apply" {
			logger.Error("MIGRATE_TOPIC_MODEL must be dry-run or apply", "value", mode)
			return 1
		}
		// Rewriting millions of rows outlasts the per-operation timeout; the signal still stops it.
		report, err := topicmigration.Run(signalCtx, client.Database(), mode == "dry-run")
		if err != nil {
			logger.Error("failed to migrate topics and trends", "error", err, "report", report)
			return 1
		}
		logger.Info("topics and trends migrated", "report", report)
	}
	logger.Info("scraper control and pipeline indexes are ready")
	return 0
}
