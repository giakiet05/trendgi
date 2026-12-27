package service

import (
	"context"
	"errors"
	"fmt"
	"github.com/giakiet05/thesis/apps/server/internal/events"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/google/uuid"
)

// ErrDevToolsUnavailable reports that the service was built without the dev tools store.
var ErrDevToolsUnavailable = errors.New("dev tools are not configured")

// latestResetAt returns the newest analytics reset time, or nil without a store or a reset.
func (s *Service) latestResetAt(ctx context.Context) (*time.Time, error) {
	if s.options.DevTools == nil {
		return nil, nil
	}
	return s.options.DevTools.LatestResetAt(ctx)
}

// ResetAnalytics deletes the topics, trends and derived rows of live data (and of every backtest series when
// includeBacktests), keeping documents, embeddings, run history and logs (v0.6 round 1, D1).
//
// Evaluations completed before the reset no longer bound the next evaluation time.
// Errors: ErrRunAlreadyActive while a pipeline run is unfinished; ErrDevToolsUnavailable; database errors.
func (s *Service) ResetAnalytics(ctx context.Context, includeBacktests bool) (model.AnalyticsReset, error) {
	if s.options.DevTools == nil {
		return model.AnalyticsReset{}, ErrDevToolsUnavailable
	}
	active, err := s.runs.Active(ctx)
	if err != nil {
		return model.AnalyticsReset{}, err
	}
	if active != nil {
		return model.AnalyticsReset{}, model.ErrRunAlreadyActive
	}
	reset, err := s.options.DevTools.ResetAnalytics(ctx, uuid.Must(uuid.NewV7()).String(), includeBacktests, s.now())
	if err != nil {
		return model.AnalyticsReset{}, err
	}
	s.publish(events.Event{Type: events.TypeAnalytics})
	s.logger.WarnContext(ctx, "analytics reset", "reset_id", reset.ID, "include_backtests", includeBacktests, "deleted", reset.Deleted)
	return reset, nil
}

// ReclusterPreview measures the window an EVALUATE run at T needs to cluster every stored document.
//
// Parameters:
//   - at: T, or nil for the newest publication time of the stored documents.
//
// Errors: ErrDevToolsUnavailable; database errors.
func (s *Service) ReclusterPreview(ctx context.Context, at *time.Time) (model.ReclusterPreview, error) {
	if s.options.DevTools == nil {
		return model.ReclusterPreview{}, ErrDevToolsUnavailable
	}
	return s.options.DevTools.ReclusterWindow(ctx, utcPointer(at), s.now())
}

// Recluster starts one EVALUATE run at T whose window covers the stored documents of up to 14 days
// (v0.6 round 1, D2); EMBED_DOCUMENTS reuses stored vectors and only encodes the missing ones.
//
// Errors: ValidationError when no document is published in the 14 days before T; the errors of
// CreateRunWithOverrides (ErrEvaluationOutOfOrder, ErrRunAlreadyActive, ErrProcessingNotConfigured…).
func (s *Service) Recluster(ctx context.Context, commandID string, at *time.Time) (model.PipelineRun, bool, error) {
	preview, err := s.ReclusterPreview(ctx, at)
	if err != nil {
		return model.PipelineRun{}, false, err
	}
	if preview.WindowHours == 0 {
		return model.PipelineRun{}, false, model.NewValidationError("evaluated_at",
			fmt.Sprintf("has no %s document published in the 14 days before it; run Reprocess to build documents of that version", preview.PreprocessingVersion))
	}
	parameters, err := s.currentParameters(ctx)
	if err != nil {
		return model.PipelineRun{}, false, err
	}
	if parameters == nil {
		return model.PipelineRun{}, false, model.ErrProcessingNotConfigured
	}
	// The window never shrinks below the configured one: the trend rules need their baseline days.
	overrides := map[string]any{"cluster_window_hours": float64(max(int64(preview.WindowHours), parameters.ClusterWindowHours))}
	evaluatedAt := preview.EvaluatedAt
	return s.CreateRunWithOverrides(ctx, commandID, model.KindEvaluate, nil, &evaluatedAt, overrides)
}

// analyticsResetLimit bounds how many analytics resets the run list marks.
const analyticsResetLimit = 50

// ListResets returns recent analytics resets, newest first, so the run list can mark when analytics restarted.
//
// Errors: ErrDevToolsUnavailable; database errors.
func (s *Service) ListResets(ctx context.Context) ([]model.AnalyticsReset, error) {
	if s.options.DevTools == nil {
		return nil, ErrDevToolsUnavailable
	}
	return s.options.DevTools.ListResets(ctx, analyticsResetLimit)
}
