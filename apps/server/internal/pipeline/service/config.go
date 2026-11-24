package service

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/events"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"github.com/google/uuid"
)

// configHistoryLimit is how many revisions the history endpoint returns.
const configHistoryLimit = 100

// currentParameters returns a copy of the parameters new runs snapshot: the stored configuration when a
// config store is set, else the environment values. Nil means the Processing stage is disabled.
func (s *Service) currentParameters(ctx context.Context) (*model.ProcessingParameters, error) {
	parameters, _, err := s.currentSnapshot(ctx)
	return parameters, err
}

// currentSnapshot is currentParameters plus the configuration revision they come from (0 without a config store).
func (s *Service) currentSnapshot(ctx context.Context) (*model.ProcessingParameters, int64, error) {
	if s.options.Processing == nil {
		return nil, 0, nil
	}
	if s.options.Config == nil {
		snapshot := *s.options.Processing
		return &snapshot, 0, nil
	}
	config, err := s.options.Config.Current(ctx, *s.options.Processing, s.now())
	if err != nil {
		return nil, 0, err
	}
	return &config.Parameters, config.Revision, nil
}

// GetConfig returns the current processing configuration (seeded from the environment on first read).
//
// Errors: ErrProcessingNotConfigured when processing or the config store is off; database errors.
func (s *Service) GetConfig(ctx context.Context) (model.ProcessingConfig, error) {
	if s.options.Processing == nil || s.options.Config == nil {
		return model.ProcessingConfig{}, model.ErrProcessingNotConfigured
	}
	return s.options.Config.Current(ctx, *s.options.Processing, s.now())
}

// UpdateConfig applies changed parameters on top of expectedRevision and records the revision.
//
// A request that changes nothing returns the current configuration without a new revision.
// Errors: ErrProcessingNotConfigured, ErrConfigRevisionConflict, ValidationError, database errors.
func (s *Service) UpdateConfig(ctx context.Context, expectedRevision int64, changes map[string]any, note string) (model.ProcessingConfig, error) {
	current, err := s.GetConfig(ctx)
	if err != nil {
		return model.ProcessingConfig{}, err
	}
	if current.Revision != expectedRevision {
		return model.ProcessingConfig{}, model.ErrConfigRevisionConflict
	}
	if len(note) > 500 {
		return model.ProcessingConfig{}, &model.ValidationError{Field: "note", Message: "must be at most 500 characters"}
	}
	parameters, applied, err := model.ApplyConfigChanges(current.Parameters, changes)
	if err != nil {
		return model.ProcessingConfig{}, err
	}
	if len(applied) == 0 {
		return current, nil
	}
	now := s.now()
	next := model.ProcessingConfig{Revision: current.Revision + 1, Parameters: parameters, UpdatedAt: now, Note: note}
	entry := model.ConfigRevision{ID: uuid.Must(uuid.NewV7()).String(), Revision: next.Revision, Changes: applied, Note: note, At: now}
	if err := s.options.Config.Update(ctx, expectedRevision, next, entry); err != nil {
		return model.ProcessingConfig{}, err
	}
	s.publish(events.Event{Type: events.TypePipelineConfig})
	s.logger.InfoContext(ctx, "processing config updated", "revision", next.Revision, "changes", len(applied))
	return next, nil
}

// ConfigHistory returns the newest configuration revisions first.
func (s *Service) ConfigHistory(ctx context.Context) ([]model.ConfigRevision, error) {
	if s.options.Processing == nil || s.options.Config == nil {
		return nil, model.ErrProcessingNotConfigured
	}
	return s.options.Config.History(ctx, configHistoryLimit)
}
