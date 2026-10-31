// Package scrapermongo persists scraper control data in MongoDB.
package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const scraperConfigsCollection = "scraper_configs"

// ConfigRepository persists scraper configurations in MongoDB.
type ConfigRepository struct {
	collection *mongo.Collection
	now        func() time.Time
}

var _ scraper.ConfigRepository = (*ConfigRepository)(nil)

// NewConfigRepository creates a MongoDB scraper-config repository.
func NewConfigRepository(database *mongo.Database) (*ConfigRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}

	return &ConfigRepository{
		collection: database.Collection(scraperConfigsCollection),
		now:        time.Now,
	}, nil
}

// FindBySource returns the current configuration for one scraper source.
func (r *ConfigRepository) FindBySource(
	ctx context.Context,
	source scraper.Source,
) (scraper.ScraperConfig, error) {
	var config scraper.ScraperConfig
	err := r.collection.FindOne(ctx, bson.M{"_id": source}).Decode(&config)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return scraper.ScraperConfig{}, scraper.ErrScraperNotFound
	}
	if err != nil {
		return scraper.ScraperConfig{}, classifyMongoError(ctx, "find scraper config", err)
	}

	return config, nil
}

// Replace atomically replaces mutable fields when expectedRevision still matches.
func (r *ConfigRepository) Replace(
	ctx context.Context,
	source scraper.Source,
	expectedRevision int64,
	replacement scraper.ConfigReplacement,
) (scraper.ScraperConfig, error) {
	filter := bson.M{
		"_id":      source,
		"revision": expectedRevision,
	}
	update := bson.M{
		"$set": bson.M{
			"is_enabled":        replacement.IsEnabled,
			"schedule":          replacement.Schedule,
			"runtime_overrides": replacement.RuntimeOverrides,
			"updated_at":        r.now().UTC(),
		},
		"$inc": bson.M{"revision": 1},
	}

	var updated scraper.ScraperConfig
	err := r.collection.FindOneAndUpdate(
		ctx,
		filter,
		update,
		options.FindOneAndUpdate().SetReturnDocument(options.After),
	).Decode(&updated)
	if err == nil {
		return updated, nil
	}
	if !errors.Is(err, mongo.ErrNoDocuments) {
		return scraper.ScraperConfig{}, classifyMongoError(ctx, "replace scraper config", err)
	}

	return scraper.ScraperConfig{}, r.classifyMissingOrConflict(ctx, source)
}

// classifyMissingOrConflict distinguishes a missing source from a stale revision.
func (r *ConfigRepository) classifyMissingOrConflict(
	ctx context.Context,
	source scraper.Source,
) error {
	err := r.collection.FindOne(
		ctx,
		bson.M{"_id": source},
		options.FindOne().SetProjection(bson.M{"_id": 1}),
	).Err()
	switch {
	case err == nil:
		return scraper.ErrConfigRevisionConflict
	case errors.Is(err, mongo.ErrNoDocuments):
		return scraper.ErrScraperNotFound
	default:
		return classifyMongoError(ctx, "classify scraper config update", err)
	}
}

// classifyMongoError preserves context errors and maps transient database
// failures to the stable domain error used by the HTTP adapter.
func classifyMongoError(ctx context.Context, operation string, err error) error {
	switch {
	case ctx.Err() != nil:
		return fmt.Errorf("%s: %w", operation, ctx.Err())
	case mongo.IsNetworkError(err), mongo.IsTimeout(err):
		return fmt.Errorf(
			"%s: %w",
			operation,
			errors.Join(scraper.ErrDatabaseUnavailable, err),
		)
	default:
		return fmt.Errorf("%s: %w", operation, err)
	}
}
