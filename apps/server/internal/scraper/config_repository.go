package scraper

import "context"

// ConfigRepository persists scraper configurations independently of the service.
type ConfigRepository interface {
	// FindBySource returns the current configuration for source.
	// Missing configurations return ErrScraperNotFound; unavailable persistence
	// returns ErrDatabaseUnavailable; context failures reach the caller.
	FindBySource(ctx context.Context, source Source) (ScraperConfig, error)

	// Replace atomically replaces mutable fields only if the stored revision
	// equals expectedRevision, increments revision, and sets updated_at in UTC.
	// Source and created_at are preserved. A nil RuntimeOverrides clears overrides.
	// Missing configurations return ErrScraperNotFound; stale revisions return
	// ErrConfigRevisionConflict; unavailable persistence returns
	// ErrDatabaseUnavailable. Context failures reach the caller.
	Replace(
		ctx context.Context,
		source Source,
		expectedRevision int64,
		replacement ConfigReplacement,
	) (ScraperConfig, error)
}
