package service

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// RunDetailRetention is how long the documents, clusters and map of a live run are kept.
//
// Only this detail expires: the run, its counters and the topics' numbers stay. Runs of a backtest series are kept
// until the series is deleted, because the replay tools read their detail.
const RunDetailRetention = 7 * 24 * time.Hour

// expireBatch bounds the runs expired by one check, so a first start on an old database works in small deletes.
const expireBatch = 20

// errDetailsNotConfigured is returned when the service was built without a run detail store.
var errDetailsNotConfigured = errors.New("run detail store is not configured")

// RunDetailStore pins runs and deletes the detail of expired ones.
type RunDetailStore interface {
	// SetPinned keeps (or stops keeping) the detail of a run; ErrRunNotFound when it does not exist.
	SetPinned(ctx context.Context, id string, pinned bool) (model.PipelineRun, error)
	// ExpireDetails deletes the detail of up to limit unpinned live runs finished before a time and returns their IDs.
	ExpireDetails(ctx context.Context, before, now time.Time, limit int64) ([]string, error)
}

// PinRun keeps the detail of a run past the retention period, or releases it again.
//
// Pinning a run whose detail already expired is a conflict: there is nothing left to keep.
func (s *Service) PinRun(ctx context.Context, id string, pinned bool) (model.PipelineRun, error) {
	if s.options.Details == nil {
		return model.PipelineRun{}, errDetailsNotConfigured
	}
	if !isCanonicalUUID(id, 0) {
		return model.PipelineRun{}, model.ErrInvalidID
	}
	run, err := s.options.Details.SetPinned(ctx, id, pinned)
	if err != nil {
		return run, err
	}
	s.logger.InfoContext(ctx, "pipeline run pin changed", "run_id", id, "pinned", pinned)
	s.publish(events.Event{Type: events.TypePipelineRun, ID: run.ID, Status: string(run.Status)})
	return run, nil
}

// RunDetailExpiry deletes expired run detail every interval until ctx is cancelled.
func (s *Service) RunDetailExpiry(ctx context.Context, interval time.Duration) {
	if s.options.Details == nil {
		return
	}
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		s.expireDetails(ctx)
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
	}
}

// expireDetails runs one check; a failure is logged and retried by the next one.
func (s *Service) expireDetails(ctx context.Context) {
	now := s.now()
	ids, err := s.options.Details.ExpireDetails(ctx, now.Add(-RunDetailRetention), now, expireBatch)
	if err != nil {
		if ctx.Err() == nil {
			s.logger.ErrorContext(ctx, "expire run details failed", "error", err)
		}
		return
	}
	if len(ids) > 0 {
		s.logger.InfoContext(ctx, "run details expired", "runs", len(ids), "run_ids", ids)
	}
}
