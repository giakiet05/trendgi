package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Default values of a scraper configuration created by bootstrap. The schedule starts disabled so a new
// source never polls on its own until an operator turns it on; runtime overrides stay empty so the
// scraper's own defaults apply.
const (
	defaultScheduleTimezone        = "Asia/Ho_Chi_Minh"
	defaultScheduleAnchorTime      = "06:00"
	defaultScheduleIntervalMinutes = 360
)

// EnsureDefaultConfigs creates the configuration of every supported source that has none yet.
//
// Existing configurations are never read back or modified ($setOnInsert only), so rerunning bootstrap
// is idempotent and keeps operator edits. A new source (Facebook in v0.7) becomes configurable on a
// server that already holds the other sources' configurations without a manual MongoDB insert.
//
// @param ctx Bounds the MongoDB calls.
// @param database Database holding scraper_configs.
// @param now Creation time stored on new configurations.
// @returns The sources whose configuration was created, or an error wrapping the failed upsert.
func EnsureDefaultConfigs(ctx context.Context, database *mongo.Database, now time.Time) ([]model.Source, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	collection := database.Collection(scraperConfigsCollection)
	created := make([]model.Source, 0)
	for _, source := range model.Sources() {
		document := bson.M{
			"is_enabled": true,
			"schedule": bson.M{"is_enabled": false, "timezone": defaultScheduleTimezone,
				"anchor_time": defaultScheduleAnchorTime, "interval_minutes": defaultScheduleIntervalMinutes},
			"runtime_overrides": bson.M{},
			"revision":          int64(1),
			"created_at":        now,
			"updated_at":        now,
		}
		result, err := collection.UpdateOne(ctx, bson.M{"_id": source}, bson.M{"$setOnInsert": document},
			options.UpdateOne().SetUpsert(true))
		if err != nil {
			return created, fmt.Errorf("ensure default %s scraper configuration: %w", source, err)
		}
		if result.UpsertedCount > 0 {
			created = append(created, source)
		}
	}
	return created, nil
}
