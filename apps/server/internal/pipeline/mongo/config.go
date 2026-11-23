package pipelinemongo

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collections of the processing configuration (v0.5 round 2).
const (
	ConfigCollection        = "processing_config"
	ConfigHistoryCollection = "processing_config_history"
	currentConfigID         = "current"
)

// ConfigRepository stores the current processing configuration and its change history.
type ConfigRepository struct {
	config  *mongo.Collection
	history *mongo.Collection
}

// NewConfigRepository binds the repository to a database without I/O.
func NewConfigRepository(database *mongo.Database) (*ConfigRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &ConfigRepository{config: database.Collection(ConfigCollection), history: database.Collection(ConfigHistoryCollection)}, nil
}

// EnsureConfigIndexes creates the history index used to list revisions newest first.
func EnsureConfigIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(ConfigHistoryCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys: bson.D{{Key: "revision", Value: -1}}, Options: options.Index().SetName("revision_desc").SetUnique(true)})
	if err != nil {
		return fmt.Errorf("create processing config history index: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// storedConfig is the single current-config document.
type storedConfig struct {
	ID                     string `bson:"_id"`
	model.ProcessingConfig `bson:",inline"`
}

// Current returns the stored configuration, seeding it with defaults (revision 1) when none exists yet.
//
// The seed is an upsert with $setOnInsert, so concurrent first reads agree on one document.
func (r *ConfigRepository) Current(ctx context.Context, defaults model.ProcessingParameters, now time.Time) (model.ProcessingConfig, error) {
	seed := model.ProcessingConfig{Revision: 1, Parameters: defaults, UpdatedAt: now}
	var stored storedConfig
	err := r.config.FindOneAndUpdate(ctx, bson.M{"_id": currentConfigID}, bson.M{"$setOnInsert": seed},
		options.FindOneAndUpdate().SetUpsert(true).SetReturnDocument(options.After)).Decode(&stored)
	if err != nil {
		return model.ProcessingConfig{}, fmt.Errorf("read processing config: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	stored.UpdatedAt = stored.UpdatedAt.UTC()
	return stored.ProcessingConfig, nil
}

// Update replaces the configuration when it is still at expectedRevision and records the revision.
//
// Returns ErrConfigRevisionConflict when another change landed first.
func (r *ConfigRepository) Update(ctx context.Context, expectedRevision int64, next model.ProcessingConfig, entry model.ConfigRevision) error {
	result, err := r.config.UpdateOne(ctx, bson.M{"_id": currentConfigID, "revision": expectedRevision}, bson.M{"$set": next})
	if err != nil {
		return fmt.Errorf("update processing config: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	if result.MatchedCount == 0 {
		return model.ErrConfigRevisionConflict
	}
	// Without a replica set there is no transaction; a failed history insert is reported but the change stays.
	if _, err := r.history.InsertOne(ctx, entry); err != nil {
		return fmt.Errorf("record processing config revision: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// History returns up to limit revisions, newest first.
func (r *ConfigRepository) History(ctx context.Context, limit int64) ([]model.ConfigRevision, error) {
	cursor, err := r.history.Find(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "revision", Value: -1}}).SetLimit(limit))
	if err != nil {
		return nil, fmt.Errorf("find processing config history: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	revisions := []model.ConfigRevision{}
	if err := cursor.All(ctx, &revisions); err != nil {
		return nil, fmt.Errorf("decode processing config history: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	for i := range revisions {
		revisions[i].At = revisions[i].At.UTC()
	}
	return revisions, nil
}
