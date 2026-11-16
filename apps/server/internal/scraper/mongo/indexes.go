package scrapermongo

import (
	"context"
	"errors"
	"fmt"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// EnsureRunIndexes enforces command idempotency and one active run per source.
// Existing duplicates fail bootstrap without removing or modifying records.
func EnsureRunIndexes(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	_, err := database.Collection(runsCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "command_id", Value: 1}}, Options: options.Index().SetName("uq_run_command").SetUnique(true)},
		{Keys: bson.D{{Key: "scraper_poll_id", Value: 1}}, Options: options.Index().SetName("uq_run_poll").SetUnique(true).SetPartialFilterExpression(bson.M{"scraper_poll_id": bson.M{"$type": "string"}})},
		{Keys: bson.D{{Key: "source", Value: 1}}, Options: options.Index().SetName("uq_active_run_source").SetUnique(true).SetPartialFilterExpression(bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}})},
		{Keys: bson.D{{Key: "source", Value: 1}, {Key: "requested_at", Value: -1}, {Key: "_id", Value: 1}}, Options: options.Index().SetName("ix_run_source_requested")},
		// One scheduled run per source and slot, so a restarted server never repeats a slot.
		{Keys: bson.D{{Key: "source", Value: 1}, {Key: "scheduled_for", Value: 1}}, Options: options.Index().SetName("uq_run_scheduled_slot").SetUnique(true).
			SetPartialFilterExpression(bson.M{"scheduled_for": bson.M{"$type": "date"}})},
	})
	if err != nil {
		return fmt.Errorf("ensure scraper run indexes: %w", err)
	}
	return nil
}

// EnsureSeedChannelIndexes idempotently creates the approved source/target index.
// Run it through the admin bootstrap before serving writes. Existing duplicate
// data or conflicting index definitions return an error without deleting data.
func EnsureSeedChannelIndexes(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	_, err := database.Collection(seedChannelsCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys:    bson.D{{Key: "source", Value: 1}, {Key: "target_key", Value: 1}},
		Options: options.Index().SetName("uq_seed_source_target").SetUnique(true),
	})
	if err != nil {
		return fmt.Errorf("ensure seed channel indexes: %w", err)
	}
	return nil
}

// EnsureKeywordIndexes creates the unique source/query index without seeding data.
// Conflicting definitions or existing duplicates fail without deleting records.
func EnsureKeywordIndexes(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	_, err := database.Collection(keywordsCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys:    bson.D{{Key: "source", Value: 1}, {Key: "query", Value: 1}},
		Options: options.Index().SetName("uq_keyword_source_query").SetUnique(true),
	})
	if err != nil {
		return fmt.Errorf("ensure keyword indexes: %w", err)
	}
	return nil
}

// MigrateRunControlIndex replaces only the active-source index during an offline
// maintenance window. The caller must stop backend writes before invoking it.
func MigrateRunControlIndex(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	collection := database.Collection(runsCollection)
	count, err := collection.CountDocuments(ctx, bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}})
	if err != nil {
		return fmt.Errorf("check active runs before index migration: %w", err)
	}
	if count != 0 {
		return errors.New("run index migration requires no active scraper runs and stopped backend writes")
	}
	if err := collection.Indexes().DropOne(ctx, "uq_active_run_source"); err != nil {
		var command mongo.CommandError
		if !errors.As(err, &command) || (command.Code != 27 && command.Code != 26) {
			return fmt.Errorf("replace active source index: %w", err)
		}
	}
	return EnsureRunIndexes(ctx, database)
}
