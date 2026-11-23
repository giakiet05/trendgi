package pipelinemongo

import (
	"context"
	"errors"
	"fmt"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// OffsetResetCollection stores Kafka read-point resets.
const OffsetResetCollection = "kafka_offset_resets"

// OffsetResetRepository persists Kafka offset resets, newest first.
type OffsetResetRepository struct{ collection *mongo.Collection }

// NewOffsetResetRepository binds the repository to a database without I/O.
//
// Parameters:
//   - database: the server database.
//
// Returns the repository or an error when database is nil.
func NewOffsetResetRepository(database *mongo.Database) (*OffsetResetRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &OffsetResetRepository{collection: database.Collection(OffsetResetCollection)}, nil
}

// EnsureOffsetResetIndexes creates the index used to find the newest reset.
func EnsureOffsetResetIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(OffsetResetCollection).Indexes().CreateOne(ctx, mongo.IndexModel{
		Keys: bson.D{{Key: "requested_at", Value: -1}}, Options: options.Index().SetName("requested_at_desc")})
	if err != nil {
		return fmt.Errorf("create offset reset index: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// Create stores one reset.
func (r *OffsetResetRepository) Create(ctx context.Context, reset model.OffsetReset) error {
	if _, err := r.collection.InsertOne(ctx, reset); err != nil {
		return fmt.Errorf("insert offset reset: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// Latest returns the newest reset, or nil when none was ever made.
func (r *OffsetResetRepository) Latest(ctx context.Context) (*model.OffsetReset, error) {
	var reset model.OffsetReset
	err := r.collection.FindOne(ctx, bson.M{}, options.FindOne().SetSort(bson.D{{Key: "requested_at", Value: -1}})).Decode(&reset)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("find latest offset reset: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return &reset, nil
}

// List returns up to limit resets, newest first.
func (r *OffsetResetRepository) List(ctx context.Context, limit int64) ([]model.OffsetReset, error) {
	cursor, err := r.collection.Find(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "requested_at", Value: -1}}).SetLimit(limit))
	if err != nil {
		return nil, fmt.Errorf("list offset resets: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	resets := []model.OffsetReset{}
	if err := cursor.All(ctx, &resets); err != nil {
		return nil, fmt.Errorf("decode offset resets: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return resets, nil
}
