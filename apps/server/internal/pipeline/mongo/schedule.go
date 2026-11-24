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

// ScheduleCollection holds the single ingest schedule document (v0.6 round 0).
const (
	ScheduleCollection = "pipeline_schedule"
	ingestScheduleID   = "ingest"
)

// ScheduleRepository stores the automatic INGEST schedule.
type ScheduleRepository struct {
	collection *mongo.Collection
}

// NewScheduleRepository binds the repository to a database without I/O.
func NewScheduleRepository(database *mongo.Database) (*ScheduleRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &ScheduleRepository{collection: database.Collection(ScheduleCollection)}, nil
}

// storedSchedule is the single schedule document.
type storedSchedule struct {
	ID                   string `bson:"_id"`
	model.IngestSchedule `bson:",inline"`
}

// Current returns the stored schedule, seeding it from defaults (revision 1) when none exists yet.
//
// The seed is an upsert with $setOnInsert, so concurrent first reads agree on one document.
func (r *ScheduleRepository) Current(ctx context.Context, defaults model.IngestSchedule, now time.Time) (model.IngestSchedule, error) {
	seed := defaults
	seed.Revision, seed.UpdatedAt = 1, now
	var stored storedSchedule
	err := r.collection.FindOneAndUpdate(ctx, bson.M{"_id": ingestScheduleID}, bson.M{"$setOnInsert": seed},
		options.FindOneAndUpdate().SetUpsert(true).SetReturnDocument(options.After)).Decode(&stored)
	if err != nil {
		return model.IngestSchedule{}, fmt.Errorf("read ingest schedule: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	stored.UpdatedAt = stored.UpdatedAt.UTC()
	return stored.IngestSchedule, nil
}

// Update replaces the schedule when it is still at expectedRevision.
//
// Returns ErrScheduleRevisionConflict when another change landed first.
func (r *ScheduleRepository) Update(ctx context.Context, expectedRevision int64, next model.IngestSchedule) error {
	result, err := r.collection.UpdateOne(ctx, bson.M{"_id": ingestScheduleID, "revision": expectedRevision}, bson.M{"$set": next})
	if err != nil {
		return fmt.Errorf("update ingest schedule: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	if result.MatchedCount == 0 {
		return model.ErrScheduleRevisionConflict
	}
	return nil
}
