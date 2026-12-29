package service

import (
	"context"
	"errors"
	"fmt"
	"math"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// ConfigRepository persists scraper configurations independently of the service.
type ConfigRepository interface {
	// FindBySource returns the current configuration for source.
	// Missing configurations return model.ErrScraperNotFound; unavailable persistence
	// returns model.ErrDatabaseUnavailable; context failures reach the caller.
	FindBySource(ctx context.Context, source model.Source) (model.ScraperConfig, error)

	// Replace atomically replaces mutable fields only if the stored revision
	// equals expectedRevision. Actual changes increment revision and set updated_at
	// in UTC; semantic no-ops return the current document unchanged.
	// model.Source and created_at are preserved. A nil model.RuntimeOverrides clears overrides.
	// Missing configurations return model.ErrScraperNotFound; stale revisions return
	// model.ErrConfigRevisionConflict; unavailable persistence returns
	// model.ErrDatabaseUnavailable. Context failures reach the caller.
	Replace(
		ctx context.Context,
		source model.Source,
		expectedRevision int64,
		replacement model.ConfigReplacement,
	) (model.ScraperConfig, error)
}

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
// Unsupported sources return model.ErrScraperNotFound; repository failures are wrapped.
func (s *ConfigService) GetConfig(ctx context.Context, source model.Source) (model.ScraperConfig, error) {
	if !source.IsValid() {
		return model.ScraperConfig{}, model.ErrScraperNotFound
	}
	config, err := s.repository.FindBySource(ctx, source)
	if err != nil {
		return model.ScraperConfig{}, fmt.Errorf("find config for scraper %q: %w", source, err)
	}
	return config, nil
}

// ReplaceConfig validates replacement and writes it against expectedRevision.
// Invalid sources return model.ErrScraperNotFound; invalid fields return model.ValidationError.
// Repository errors retain their classification through wrapping.
func (s *ConfigService) ReplaceConfig(
	ctx context.Context,
	source model.Source,
	expectedRevision int64,
	replacement model.ConfigReplacement,
) (model.ScraperConfig, error) {
	if !source.IsValid() {
		return model.ScraperConfig{}, model.ErrScraperNotFound
	}
	if expectedRevision < 1 {
		return model.ScraperConfig{}, model.NewValidationError("expected_revision", "must be greater than zero")
	}
	if err := validateSchedule(replacement.Schedule); err != nil {
		return model.ScraperConfig{}, err
	}
	if err := validateScheduleChoices(source, replacement.Schedule); err != nil {
		return model.ScraperConfig{}, err
	}
	if err := validateRuntimeOverrides(source, replacement.RuntimeOverrides); err != nil {
		return model.ScraperConfig{}, err
	}

	config, err := s.repository.Replace(ctx, source, expectedRevision, replacement)
	if err != nil {
		return model.ScraperConfig{}, fmt.Errorf("replace config for scraper %q: %w", source, err)
	}
	return config, nil
}

// ReplaceSchedule validates schedule and saves it against expectedRevision, keeping the stored enabled
// state and runtime overrides (plan v0.9 section 3.8: the dashboard saves the schedule apart from the
// parameters). The configuration keeps one revision, so a schedule change also bumps it.
//
// Invalid sources return model.ErrScraperNotFound; invalid fields return model.ValidationError; a stored
// revision other than expectedRevision returns model.ErrConfigRevisionConflict. Repository errors keep
// their classification through wrapping.
func (s *ConfigService) ReplaceSchedule(
	ctx context.Context,
	source model.Source,
	expectedRevision int64,
	schedule model.Schedule,
) (model.ScraperConfig, error) {
	if !source.IsValid() {
		return model.ScraperConfig{}, model.ErrScraperNotFound
	}
	if expectedRevision < 1 {
		return model.ScraperConfig{}, model.NewValidationError("expected_revision", "must be greater than zero")
	}
	if err := validateSchedule(schedule); err != nil {
		return model.ScraperConfig{}, err
	}
	if err := validateScheduleChoices(source, schedule); err != nil {
		return model.ScraperConfig{}, err
	}
	current, err := s.repository.FindBySource(ctx, source)
	if err != nil {
		return model.ScraperConfig{}, fmt.Errorf("find config for scraper %q: %w", source, err)
	}
	// Checked here too so a stale request never pairs its schedule with parameters it has not seen;
	// Replace checks the revision again atomically.
	if current.Revision != expectedRevision {
		return model.ScraperConfig{}, fmt.Errorf("replace schedule for scraper %q: %w", source, model.ErrConfigRevisionConflict)
	}
	config, err := s.repository.Replace(ctx, source, expectedRevision, model.ConfigReplacement{
		IsEnabled: current.IsEnabled, Schedule: schedule, RuntimeOverrides: current.RuntimeOverrides,
	})
	if err != nil {
		return model.ScraperConfig{}, fmt.Errorf("replace schedule for scraper %q: %w", source, err)
	}
	return config, nil
}

// validateSchedule checks the timezone, canonical HH:mm anchor, and positive interval.
// Disabled schedules still require valid settings so they can be enabled safely.
func validateSchedule(schedule model.Schedule) error {
	if schedule.Timezone == "" || schedule.Timezone == "Local" {
		return model.NewValidationError("schedule.timezone", "must be a valid IANA timezone")
	}
	if _, err := time.LoadLocation(schedule.Timezone); err != nil {
		return model.NewValidationError("schedule.timezone", "must be a valid IANA timezone")
	}

	anchor, err := time.Parse("15:04", schedule.AnchorTime)
	if err != nil || anchor.Format("15:04") != schedule.AnchorTime {
		return model.NewValidationError("schedule.anchor_time", "must use HH:mm format")
	}
	if schedule.IntervalMinutes <= 0 {
		return model.NewValidationError("schedule.interval_minutes", "must be greater than zero")
	}
	return nil
}

// validateScheduleChoices checks the target scope and the mode of a schedule against its source.
//
// Returns a model.ValidationError on `schedule.target_scope` or `schedule.mode`, or nil.
func validateScheduleChoices(source model.Source, schedule model.Schedule) error {
	if err := validateScheduleScope(source, schedule.TargetScope); err != nil {
		return err
	}
	switch schedule.Mode {
	case "", model.ScheduleModeSlots:
		return nil
	case model.ScheduleModeQueue:
		if source == model.SourceNews {
			return model.NewValidationError("schedule.mode", "News reads feeds on its schedule; use SCHEDULE")
		}
		return nil
	default:
		return model.NewValidationError("schedule.mode", "must be QUEUE or SCHEDULE")
	}
}

// validateScheduleScope checks the scheduled target scope: empty (ALL), ALL, SEEDS or KEYWORDS, and
// never KEYWORDS for News, which has no keyword search (the same rule as a manual run).
//
// Parameters:
//   - source: scraper the schedule belongs to.
//   - scope: requested scope.
//
// Returns a model.ValidationError on `schedule.target_scope`, or nil.
func validateScheduleScope(source model.Source, scope model.RunTargetScope) error {
	switch scope {
	case "", model.RunTargetsAll, model.RunTargetsSeeds:
		return nil
	case model.RunTargetsKeywords:
		if source == model.SourceNews {
			return model.NewValidationError("schedule.target_scope", "News has no keyword targets; use ALL or SEEDS")
		}
		return nil
	default:
		return model.NewValidationError("schedule.target_scope", "must be ALL, SEEDS, or KEYWORDS")
	}
}

// maxCaptchaReloadRounds matches the bound the TikTok scraper accepts for captcha_reload_rounds.
const maxCaptchaReloadRounds = 10

// validateRuntimeOverrides checks source support and numeric override constraints.
// Nil overrides preserve the scraper's environment defaults.
func validateRuntimeOverrides(source model.Source, overrides *model.RuntimeOverrides) error {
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
		{"comments_per_target", overrides.CommentsPerTarget},
		{"comments_per_post", overrides.CommentsPerPost},
	}
	for _, field := range positiveIntegers {
		if field.value != nil && *field.value <= 0 {
			return model.NewValidationError("runtime_overrides."+field.name, "must be greater than zero")
		}
	}

	if rounds := overrides.CaptchaReloadRounds; rounds != nil && (*rounds < 0 || *rounds > maxCaptchaReloadRounds) {
		return model.NewValidationError("runtime_overrides.captcha_reload_rounds", fmt.Sprintf("must be between 0 and %d", maxCaptchaReloadRounds))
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
			return model.NewValidationError("runtime_overrides."+field.name, "must be a positive finite number")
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
			return model.NewValidationError("runtime_overrides."+field.name, "must be a nonnegative finite number")
		}
	}

	if overrides.TargetDelayMinSeconds != nil && overrides.TargetDelayMaxSeconds != nil &&
		*overrides.TargetDelayMinSeconds > *overrides.TargetDelayMaxSeconds {
		return model.NewValidationError("runtime_overrides.target_delay_min_seconds", "must not exceed target_delay_max_seconds")
	}
	return nil
}

// validateAllowedOverrides rejects configured fields unsupported by source.
func validateAllowedOverrides(source model.Source, overrides *model.RuntimeOverrides) error {
	switch source {
	case model.SourceThreads:
		return rejectConfiguredOverrides(source,
			overridePresence{"captcha_reload_rounds", overrides.CaptchaReloadRounds != nil},
			overridePresence{"fetch_transcript", overrides.FetchTranscript != nil},
			overridePresence{"fetch_comments", overrides.FetchComments != nil},
			overridePresence{"comments_per_target", overrides.CommentsPerTarget != nil},
			overridePresence{"comments_per_post", overrides.CommentsPerPost != nil},
			overridePresence{"request_timeout_seconds", overrides.RequestTimeoutSeconds != nil},
			overridePresence{"target_delay_min_seconds", overrides.TargetDelayMinSeconds != nil},
			overridePresence{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case model.SourceTikTok:
		return rejectConfiguredOverrides(source,
			overridePresence{"fetch_comments", overrides.FetchComments != nil},
			overridePresence{"comments_per_target", overrides.CommentsPerTarget != nil},
			overridePresence{"comments_per_post", overrides.CommentsPerPost != nil},
			overridePresence{"request_timeout_seconds", overrides.RequestTimeoutSeconds != nil},
			overridePresence{"target_delay_seconds", overrides.TargetDelaySeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case model.SourceFacebook:
		return rejectConfiguredOverrides(source,
			overridePresence{"captcha_reload_rounds", overrides.CaptchaReloadRounds != nil},
			overridePresence{"fetch_transcript", overrides.FetchTranscript != nil},
			overridePresence{"fetch_comments", overrides.FetchComments != nil},
			overridePresence{"comments_per_target", overrides.CommentsPerTarget != nil},
			overridePresence{"comments_per_post", overrides.CommentsPerPost != nil},
			overridePresence{"request_timeout_seconds", overrides.RequestTimeoutSeconds != nil},
			overridePresence{"target_delay_seconds", overrides.TargetDelaySeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case model.SourceYouTube:
		return rejectConfiguredOverrides(source,
			overridePresence{"captcha_reload_rounds", overrides.CaptchaReloadRounds != nil},
			overridePresence{"target_delay_min_seconds", overrides.TargetDelayMinSeconds != nil},
			overridePresence{"target_delay_max_seconds", overrides.TargetDelayMaxSeconds != nil},
			overridePresence{"worker_count", overrides.WorkerCount != nil},
			overridePresence{"item_limit_per_feed", overrides.ItemLimitPerFeed != nil},
		)
	case model.SourceNews:
		return rejectConfiguredOverrides(source,
			overridePresence{"captcha_reload_rounds", overrides.CaptchaReloadRounds != nil},
			overridePresence{"download_images", overrides.DownloadImages != nil},
			overridePresence{"fetch_transcript", overrides.FetchTranscript != nil},
			overridePresence{"fetch_comments", overrides.FetchComments != nil},
			overridePresence{"comments_per_target", overrides.CommentsPerTarget != nil},
			overridePresence{"comments_per_post", overrides.CommentsPerPost != nil},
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
		return model.ErrScraperNotFound
	}
}

// overridePresence records whether one source-specific override was configured.
type overridePresence struct {
	name  string
	isSet bool
}

// rejectConfiguredOverrides returns a validation error for the first set field.
func rejectConfiguredOverrides(source model.Source, fields ...overridePresence) error {
	for _, field := range fields {
		if field.isSet {
			return model.NewValidationError("runtime_overrides."+field.name, fmt.Sprintf("is not supported by %s", source))
		}
	}
	return nil
}

// isFinite reports whether value is neither NaN nor infinite.
func isFinite(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0)
}
