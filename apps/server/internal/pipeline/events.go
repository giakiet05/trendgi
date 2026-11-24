package pipeline

import (
	"context"
	"log/slog"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	pipelinemongo "github.com/giakiet05/thesis/apps/server/internal/pipeline/mongo"
)

// publishingRuns announces every stored change of a pipeline run (v0.6 round 2, SSE).
type publishingRuns struct {
	*pipelinemongo.RunRepository
	events events.Publisher
}

// announce publishes the run's current state after a successful write.
func (r publishingRuns) announce(run model.PipelineRun) {
	r.events.Publish(events.Event{Type: events.TypePipelineRun, ID: run.ID, Status: string(run.Status)})
}

// Create stores a run and announces it when it is new.
func (r publishingRuns) Create(ctx context.Context, run model.PipelineRun) (model.PipelineRun, bool, error) {
	stored, created, err := r.RunRepository.Create(ctx, run)
	if err == nil && created {
		r.announce(stored)
	}
	return stored, created, err
}

// Save stores a run's progress and announces it.
func (r publishingRuns) Save(ctx context.Context, run model.PipelineRun) (model.PipelineRun, error) {
	stored, err := r.RunRepository.Save(ctx, run)
	if err == nil {
		r.announce(stored)
	}
	return stored, err
}

// RequestControl stores a control request and announces it.
func (r publishingRuns) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.PipelineRun, error) {
	stored, err := r.RunRepository.RequestControl(ctx, id, expected, action, now)
	if err == nil {
		r.announce(stored)
	}
	return stored, err
}

// publishingBacktests announces every stored change of a backtest series.
type publishingBacktests struct {
	*pipelinemongo.BacktestRepository
	events events.Publisher
}

// Create stores a series and announces it.
func (r publishingBacktests) Create(ctx context.Context, series model.BacktestSeries) error {
	err := r.BacktestRepository.Create(ctx, series)
	if err == nil {
		r.events.Publish(events.Event{Type: events.TypePipelineBacktest, ID: series.ID, Status: string(series.Status)})
	}
	return err
}

// Save stores a series' progress and announces it.
func (r publishingBacktests) Save(ctx context.Context, series model.BacktestSeries) (model.BacktestSeries, error) {
	stored, err := r.BacktestRepository.Save(ctx, series)
	if err == nil {
		r.events.Publish(events.Event{Type: events.TypePipelineBacktest, ID: stored.ID, Status: string(stored.Status)})
	}
	return stored, err
}

// activeRunLister lists unfinished runs for the log watcher.
type activeRunLister interface {
	ListActive(context.Context) ([]model.PipelineRun, error)
}

// latestLineReader reads the newest log line ID of a run.
type latestLineReader interface {
	LatestLineID(context.Context, string) (string, error)
}

// watchRunLogs announces new log lines of active pipeline runs.
//
// The Processor writes log lines straight into MongoDB, so the server only learns about them by looking:
// one indexed lookup per active run per interval, and nothing at all while no run is active.
func watchRunLogs(ctx context.Context, runs activeRunLister, logs latestLineReader, publisher events.Publisher, logger *slog.Logger, interval time.Duration) {
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	seen := map[string]string{}
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
		active, err := runs.ListActive(ctx)
		if err != nil {
			if ctx.Err() == nil {
				logger.WarnContext(ctx, "list active runs for log events failed", "error", err)
			}
			continue
		}
		current := make(map[string]string, len(active))
		for _, run := range active {
			latest, err := logs.LatestLineID(ctx, run.ID)
			if err != nil {
				if ctx.Err() == nil {
					logger.WarnContext(ctx, "read latest run log line failed", "run_id", run.ID, "error", err)
				}
				continue
			}
			current[run.ID] = latest
			if latest != "" && latest != seen[run.ID] {
				publisher.Publish(events.Event{Type: events.TypeRunLog, ID: run.ID, Source: "pipeline"})
			}
		}
		seen = current
	}
}
