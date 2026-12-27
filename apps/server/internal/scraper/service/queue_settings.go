package service

import (
	"context"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// defaultSettings returns the settings of a source without admin changes: the built-in defaults, and for
// TikTok the pace this deployment sets.
func (s *QueueService) defaultSettings(source model.Source) model.QueueSettings {
	cfg := model.DefaultQueueSettings(source)
	if source != model.SourceTikTok {
		return cfg
	}
	if s.tiktok.BatchSize > 0 {
		cfg.BatchSize = s.tiktok.BatchSize
		cfg.KeywordsPerBatch = min(cfg.KeywordsPerBatch, cfg.BatchSize)
	}
	if s.tiktok.BatchWait > 0 {
		cfg.BatchWait = s.tiktok.BatchWait
	}
	if delay := s.tiktok.TargetDelay; delay > 0 {
		cfg.DelayStart, cfg.DelayMin, cfg.DelayMax = delay, delay, delay
	}
	return cfg
}

// settings returns the settings in use for a source and what an admin saved. Saved values that no longer pass
// the checks, for example after an upgrade narrowed a limit, are ignored so the source keeps crawling.
func (s *QueueService) settings(ctx context.Context, source model.Source) (model.QueueSettings, model.StoredQueueSettings, error) {
	defaults := s.defaultSettings(source)
	stored, err := s.deps.States.Settings(ctx, source)
	if err != nil {
		return defaults, stored, fmt.Errorf("read crawl queue settings: %w", err)
	}
	stored.Source = source
	cfg, err := defaults.With(source, stored.Known())
	if err != nil {
		s.deps.Logger.ErrorContext(ctx, "saved crawl queue settings ignored", "source", source, "revision", stored.Revision, "error", err)
		return defaults, stored, nil
	}
	return cfg, stored, nil
}

// checkQueueSource refuses sources without queue settings.
func checkQueueSource(source model.Source) error {
	if !source.IsValid() {
		return model.ErrScraperNotFound
	}
	if source == model.SourceNews {
		return model.NewValidationError("source", "News is not crawled by the queue")
	}
	return nil
}

// GetSettings returns the queue settings of a source.
//
// Returns model.ErrScraperNotFound for an unknown source, a validation error for News, or the store's error.
func (s *QueueService) GetSettings(ctx context.Context, source model.Source) (model.QueueSettingsView, error) {
	if err := checkQueueSource(source); err != nil {
		return model.QueueSettingsView{}, err
	}
	cfg, stored, err := s.settings(ctx, source)
	if err != nil {
		return model.QueueSettingsView{}, err
	}
	return model.QueueSettingsView{Source: source, Defaults: s.defaultSettings(source), Current: cfg, Revision: stored.Revision, UpdatedAt: stored.UpdatedAt}, nil
}

// SaveSettings replaces the values an admin changed. They apply from the next check of the queue; a batch that
// is already running keeps the values it started with.
//
// Parameters:
//   - source: source to change.
//   - expectedRevision: revision the admin saw, zero before the first save.
//   - values: values by setting key and in its unit; settings left out return to their defaults.
//
// Returns a validation error naming a refused value, model.ErrConfigRevisionConflict when someone else saved
// in between, or the store's error.
func (s *QueueService) SaveSettings(ctx context.Context, source model.Source, expectedRevision int64, values map[string]float64) (model.QueueSettingsView, error) {
	if err := checkQueueSource(source); err != nil {
		return model.QueueSettingsView{}, err
	}
	defaults := s.defaultSettings(source)
	cfg, err := defaults.With(source, values)
	if err != nil {
		return model.QueueSettingsView{}, err
	}
	// Only differences are kept, so an untouched setting follows its default when a release changes it.
	changed := map[string]float64{}
	for _, field := range model.QueueSettingFields(source) {
		if value := field.Value(cfg); value != field.Value(defaults) {
			changed[field.Key] = value
		}
	}
	// The queue must not store a source state it read before the change on top of the one adjusted below.
	s.starting.Lock()
	defer s.starting.Unlock()
	previous, _, err := s.settings(ctx, source)
	if err != nil {
		return model.QueueSettingsView{}, err
	}
	now := s.now().UTC().Truncate(time.Millisecond)
	stored, err := s.deps.States.SaveSettings(ctx, model.StoredQueueSettings{Source: source, Values: changed, Revision: expectedRevision, UpdatedAt: &now})
	if err != nil {
		return model.QueueSettingsView{}, fmt.Errorf("save crawl queue settings of %q: %w", source, err)
	}
	s.deps.Logger.InfoContext(ctx, "crawl queue settings saved", "source", source, "revision", stored.Revision, "changed", changed)
	if err := s.applySettings(ctx, source, previous, cfg, now); err != nil {
		// The settings are stored and used; only targets scheduled earlier keep their old times once.
		s.deps.Logger.ErrorContext(ctx, "reschedule crawl queue after new settings failed", "source", source, "error", err)
	}
	return model.QueueSettingsView{Source: source, Defaults: defaults, Current: cfg, Revision: stored.Revision, UpdatedAt: stored.UpdatedAt}, nil
}

// applySettings makes new settings count for what was already scheduled: a new daily cap frees the source from
// the gap its latest batch paid under the old one, and targets whose interval became shorter come forward.
// Longer intervals start with a target's next crawl.
func (s *QueueService) applySettings(ctx context.Context, source model.Source, previous, cfg model.QueueSettings, now time.Time) error {
	if previous.TargetsPerDay != cfg.TargetsPerDay {
		state, err := s.deps.States.Source(ctx, source)
		if err != nil {
			return err
		}
		if state.NextBatchAt != nil {
			state.NextBatchAt = nil
			if err := s.deps.States.SaveSource(ctx, state); err != nil {
				return err
			}
		}
	}
	_, hot, err := s.activeTargets(ctx, cfg, source)
	if err != nil {
		return err
	}
	states, err := s.deps.States.States(ctx, source)
	if err != nil {
		return err
	}
	var moved []model.CrawlState
	for id, state := range states {
		// Failed targets wait for their retry, and targets never crawled for their first turn.
		if state.LastSuccessAt == nil || state.ConsecutiveFailures > 0 {
			continue
		}
		interval := targetInterval(cfg, state, hot[id], now)
		if interval >= targetInterval(previous, state, hot[id], now) {
			continue
		}
		due := state.LastSuccessAt.Add(interval)
		// A target of a batch cancelled moments ago keeps its short rest.
		if rested := state.UpdatedAt.Add(cfg.CancelDelay); rested.After(due) {
			due = rested
		}
		if due.Before(state.NextDueAt) {
			state.NextDueAt, state.IntervalHours = due, int(interval/time.Hour)
			moved = append(moved, state)
		}
	}
	return s.deps.States.SaveStates(ctx, moved)
}

// targetInterval returns the time between two crawls of a seed or keyword under the given settings.
func targetInterval(cfg model.QueueSettings, state model.CrawlState, hot bool, now time.Time) time.Duration {
	if state.Kind == model.TargetKindKeyword {
		return keywordInterval(cfg, state, hot)
	}
	return seedInterval(cfg, state, now)
}
