package scraper

import (
	"context"
	"errors"
	"fmt"
	"math"
	"time"
)

// ConfigService validates scraper configuration and delegates persistence.
type ConfigService struct {
	repository ConfigRepository
}

// NewConfigService creates a service using the supplied repository.
// A nil repository returns an error.
func NewConfigService(repository ConfigRepository) (*ConfigService, error) {
	if repository == nil {
		return nil, errors.New("config repository is required")
	}
	return &ConfigService{repository: repository}, nil
}

// GetConfig returns the current config for source using the supplied context.
// Unsupported sources return ErrScraperNotFound; repository failures are wrapped.
func (s *ConfigService) GetConfig(ctx context.Context, source Source) (ScraperConfig, error) {
	if !source.IsValid() {
		return ScraperConfig{}, ErrScraperNotFound
	}
	config, err := s.repository.FindBySource(ctx, source)
	if err != nil {
		return ScraperConfig{}, fmt.Errorf("find config for scraper %q: %w", source, err)
	}
	return config, nil
}

// ReplaceConfig validates replacement and writes it against expectedRevision.
// Invalid sources return ErrScraperNotFound; invalid fields return ValidationError.
// Repository errors retain their classification through wrapping.
func (s *ConfigService) ReplaceConfig(
	ctx context.Context,
	source Source,
	expectedRevision int64,
	replacement ConfigReplacement,
) (ScraperConfig, error) {
	if !source.IsValid() {
		return ScraperConfig{}, ErrScraperNotFound
	}
	if expectedRevision < 1 {
		return ScraperConfig{}, newValidationError("expected_revision", "must be greater than zero")
	}
	if err := validateSchedule(replacement.Schedule); err != nil {
		return ScraperConfig{}, err
	}
	if err := validateRuntimeOverrides(source, replacement.RuntimeOverrides); err != nil {
		return ScraperConfig{}, err
	}

	config, err := s.repository.Replace(ctx, source, expectedRevision, replacement)
	if err != nil {
		return ScraperConfig{}, fmt.Errorf("replace config for scraper %q: %w", source, err)
	}
	return config, nil
}

// validateSchedule checks the timezone, canonical HH:mm anchor, and positive interval.
// Disabled schedules still require valid settings so they can be enabled safely.
func validateSchedule(schedule Schedule) error {
	if schedule.Timezone == "" || schedule.Timezone == "Local" {
		return newValidationError("schedule.timezone", "must be a valid IANA timezone")
	}
	if _, err := time.LoadLocation(schedule.Timezone); err != nil {
		return newValidationError("schedule.timezone", "must be a valid IANA timezone")
	}

	anchor, err := time.Parse("15:04", schedule.AnchorTime)
	if err != nil || anchor.Format("15:04") != schedule.AnchorTime {
		return newValidationError("schedule.anchor_time", "must use HH:mm format")
	}
	if schedule.IntervalMinutes <= 0 {
		return newValidationError("schedule.interval_minutes", "must be greater than zero")
	}
	return nil
}

// validateRuntimeOverrides checks source support and numeric override constraints.
// Nil overrides preserve the scraper's environment defaults.
func validateRuntimeOverrides(source Source, overrides *RuntimeOverrides) error {
	if overrides == nil {
		return nil
	}
	if err := validateAllowedOverrides(source, overrides); err != nil {
		return err
	}

	positiveIntegers := []struct {
		name  string
		value *int
	}{
		{"seed_item_limit", overrides.SeedItemLimit},
		{"keyword_item_limit", overrides.KeywordItemLimit},
		{"worker_count", overrides.WorkerCount},
		{"item_limit_per_feed", overrides.ItemLimitPerFeed},
	}
	for _, field := range positiveIntegers {
		if field.value != nil && *field.value <= 0 {
			return newValidationError("runtime_overrides."+field.name, "must be greater than zero")
		}
	}

	positiveNumbers := []struct {
		name  string
		value *float64
	}{
		{"seed_timeout_seconds", overrides.SeedTimeoutSeconds},
		{"keyword_timeout_seconds", overrides.KeywordTimeoutSeconds},
		{"poll_timeout_seconds", overrides.PollTimeoutSeconds},
		{"request_timeout_seconds", overrides.RequestTimeoutSeconds},
	}
	for _, field := range positiveNumbers {
		if field.value != nil && (!isFinite(*field.value) || *field.value <= 0) {
			return newValidationError("runtime_overrides."+field.name, "must be a positive finite number")
		}
	}

	delays := []struct {
		name  string
		value *float64
	}{
		{"target_delay_seconds", overrides.TargetDelaySeconds},
		{"target_delay_min_seconds", overrides.TargetDelayMinSeconds},
		{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds},
	}
	for _, field := range delays {
		if field.value != nil && (!isFinite(*field.value) || *field.value < 0) {
			return newValidationError("runtime_overrides."+field.name, "must be a nonnegative finite number")
		}
	}

	if overrides.TargetDelayMinSeconds != nil && overrides.TargetDelayMaxSeconds != nil &&
		*overrides.TargetDelayMinSeconds > *overrides.TargetDelayMaxSeconds {
		return newValidationError("runtime_overrides.target_delay_min_seconds", "must not exceed target_delay_max_seconds")
	}
	return nil
}

// validateAllowedOverrides rejects configured fields unsupported by source.
func validateAllowedOverrides(source Source, overrides *RuntimeOverrides) error {
	switch source {
	case SourceThreads:
		return rejectConfiguredOverrides(source,
			overridePresence{"request_timeout_seconds", overrides.RequestTimeoutSeconds != nil},
			overridePresence{"target_delay_min_seconds", overrides.TargetDelayMinSeconds != nil},
			overridePresence{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case SourceTikTok:
		return rejectConfiguredOverrides(source,
			overridePresence{"request_timeout_seconds", overrides.RequestTimeoutSeconds != nil},
			overridePresence{"target_delay_seconds", overrides.TargetDelaySeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case SourceYouTube:
		return rejectConfiguredOverrides(source,
			overridePresence{"target_delay_min_seconds", overrides.TargetDelayMinSeconds != nil},
			overridePresence{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case SourceNews:
		return rejectConfiguredOverrides(source,
			overridePresence{"seed_item_limit", overrides.SeedItemLimit != nil},
			overridePresence{"keyword_item_limit", overrides.KeywordItemLimit != nil},
			overridePresence{"seed_timeout_seconds", overrides.SeedTimeoutSeconds != nil},
			overridePresence{"keyword_timeout_seconds", overrides.KeywordTimeoutSeconds != nil},
			overridePresence{"poll_timeout_seconds", overrides.PollTimeoutSeconds != nil},
			overridePresence{"target_delay_seconds", overrides.TargetDelaySeconds != nil},
			overridePresence{"target_delay_min_seconds", overrides.TargetDelayMinSeconds != nil},
			overridePresence{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds != nil},
		)
	default:
		return ErrScraperNotFound
	}
}

// overridePresence records whether one source-specific override was configured.
type overridePresence struct {
	name  string
	isSet bool
}

// rejectConfiguredOverrides returns a validation error for the first set field.
func rejectConfiguredOverrides(source Source, fields ...overridePresence) error {
	for _, field := range fields {
		if field.isSet {
			return newValidationError("runtime_overrides."+field.name, fmt.Sprintf("is not supported by %s", source))
		}
	}
	return nil
}

// isFinite reports whether value is neither NaN nor infinite.
func isFinite(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0)
}
