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
	config, err := s.currentConfig(ctx)
	if err != nil {
		return nil, 0, err
	}
	return &config.Parameters, config.Revision, nil
}

// currentConfig reads the stored configuration and completes it from the environment (see withEnvironment).
func (s *Service) currentConfig(ctx context.Context) (model.ProcessingConfig, error) {
	config, err := s.options.Config.Current(ctx, *s.options.Processing, s.now())
	if err != nil {
		return model.ProcessingConfig{}, err
	}
	config.Parameters = withEnvironment(config.Parameters, *s.options.Processing)
	return config, nil
}

// withEnvironment completes a stored configuration with environment values it cannot carry itself.
//
// The stored document is seeded once, so parameters added later (plan v0.8: compose recipe, keyword review,
// reduction, burst) are empty in configurations created before them; empty means never set, because the form
// only offers concrete choices, so they take the environment value. The TrendScore parameters are not in the
// form at all and always come from the environment, so a deploy can change the weights (plan v0.8 3.5).
func withEnvironment(stored, env model.ProcessingParameters) model.ProcessingParameters {
	stored.Score = env.Score
	if stored.ComposeRecipe == "" {
		stored.ComposeRecipe = env.ComposeRecipe
	}
	if stored.KeywordReviewMode == "" {
		stored.KeywordReviewMode = env.KeywordReviewMode
	}
	if stored.ClusteringMethod == "" {
		stored.ClusteringMethod = env.ClusteringMethod
	}
	if stored.Reduction == "" {
		stored.Reduction = env.Reduction
	}
	if stored.BurstMode == "" {
		stored.BurstMode = env.BurstMode
	}
	if stored.BurstAlpha == nil {
		stored.BurstAlpha = env.BurstAlpha
	}
	if stored.BurstWindowHours == nil {
		stored.BurstWindowHours = env.BurstWindowHours
	}
	if stored.TopicMatchMinTopicShare == nil {
		stored.TopicMatchMinTopicShare = env.TopicMatchMinTopicShare
	}
	if stored.TopicJoinMinLexCos == nil {
		stored.TopicJoinMinLexCos = env.TopicJoinMinLexCos
	}
	if stored.TopicGuardDropRemnantBelow == nil {
		stored.TopicGuardDropRemnantBelow = env.TopicGuardDropRemnantBelow
	}
	if stored.SourceMaxShare == nil {
		stored.SourceMaxShare = env.SourceMaxShare
	}
	if stored.ValleyCarve == nil && env.ValleyCarve != nil {
		// Configurations seeded before v0.9.7 have no valley_carve block (ADR-0048).
		block := *env.ValleyCarve
		stored.ValleyCarve = &block
	}
	return stored
}

// GetConfig returns the current processing configuration (seeded from the environment on first read).
//
// Errors: ErrProcessingNotConfigured when processing or the config store is off; database errors.
func (s *Service) GetConfig(ctx context.Context) (model.ProcessingConfig, error) {
	if s.options.Processing == nil || s.options.Config == nil {
		return model.ProcessingConfig{}, model.ErrProcessingNotConfigured
	}
	return s.currentConfig(ctx)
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
