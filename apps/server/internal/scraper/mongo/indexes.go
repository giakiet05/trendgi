package scrapermongo

import (
	"context"
	"errors"
	"fmt"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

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
