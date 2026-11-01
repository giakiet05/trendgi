// Package scrapermongo persists scraper control data in MongoDB.
package scrapermongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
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

var _ service.ConfigRepository = (*ConfigRepository)(nil)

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
	source model.Source,
) (model.ScraperConfig, error) {
	var config model.ScraperConfig
	err := r.collection.FindOne(ctx, bson.M{"_id": source}).Decode(&config)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperConfig{}, model.ErrScraperNotFound
	}
	if err != nil {
		return model.ScraperConfig{}, classifyMongoError(ctx, "find scraper config", err)
	}

	return config, nil
}

// Replace atomically replaces mutable fields when expectedRevision still matches.
func (r *ConfigRepository) Replace(
	ctx context.Context,
	source model.Source,
	expectedRevision int64,
	replacement model.ConfigReplacement,
) (model.ScraperConfig, error) {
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

	var updated model.ScraperConfig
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
		return model.ScraperConfig{}, classifyMongoError(ctx, "replace scraper config", err)
	}

	return model.ScraperConfig{}, r.classifyMissingOrConflict(ctx, source)
}

// classifyMissingOrConflict distinguishes a missing source from a stale revision.
func (r *ConfigRepository) classifyMissingOrConflict(
	ctx context.Context,
	source model.Source,
) error {
	err := r.collection.FindOne(
		ctx,
		bson.M{"_id": source},
		options.FindOne().SetProjection(bson.M{"_id": 1}),
	).Err()
	switch {
	case err == nil:
		return model.ErrConfigRevisionConflict
	case errors.Is(err, mongo.ErrNoDocuments):
		return model.ErrScraperNotFound
	default:
		return classifyMongoError(ctx, "classify scraper config update", err)
	}
}
