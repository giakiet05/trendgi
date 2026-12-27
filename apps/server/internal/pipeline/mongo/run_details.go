package pipelinemongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// runDetailCollections hold what one run looked at; every row carries the run ID.
var runDetailCollections = []string{"run_documents", "run_clusters", "run_cluster_maps"}

// RunDetailRepository pins runs and deletes the detail of expired ones.
type RunDetailRepository struct {
	database *mongo.Database
	runs     *RunRepository
}

// NewRunDetailRepository binds the repository to a database without I/O.
func NewRunDetailRepository(database *mongo.Database) (*RunDetailRepository, error) {
	runs, err := NewRunRepository(database)
	if err != nil {
		return nil, err
	}
	return &RunDetailRepository{database: database, runs: runs}, nil
}

// SetPinned marks or releases a run; the revision grows so a concurrent tracker save never undoes it.
//
// Returns ErrRunNotFound, ErrRunDetailsExpired when there is no detail left to keep, or a database error.
func (r *RunDetailRepository) SetPinned(ctx context.Context, id string, pinned bool) (model.PipelineRun, error) {
	filter := bson.M{"_id": id}
	if pinned {
		filter["details_expired_at"] = nil
	}
	var run model.PipelineRun
	err := r.runs.collection.FindOneAndUpdate(ctx, filter, bson.M{"$set": bson.M{"pinned": pinned}, "$inc": bson.M{"revision": 1}},
		options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		if _, err := r.runs.FindByID(ctx, id); err != nil {
			return run, err
		}
		return run, model.ErrRunDetailsExpired
	}
	if err != nil {
		return run, classify(ctx, "pin pipeline run", err)
	}
	return run, nil
}

// ExpireDetails deletes the detail of the oldest unpinned live runs that finished before a time.
//
// Backtest runs (with a topic namespace) and unfinished runs are never touched, and neither is the newest completed
// live run, so a pipeline that stood still for weeks can still show its last result. Rows go first and the mark last:
// a failure in between is repeated by the next check.
func (r *RunDetailRepository) ExpireDetails(ctx context.Context, before, now time.Time, limit int64) ([]string, error) {
	live := bson.M{"parameters.topic_namespace": liveScope, "finished_at": bson.M{"$lt": before}, "pinned": bson.M{"$ne": true},
		"details_expired_at": nil, "status": bson.M{"$nin": model.ActiveRunStatuses()}}
	latest, err := r.runs.findOptional(ctx, bson.M{"parameters.topic_namespace": liveScope, "status": model.RunCompleted,
		"steps.name": model.StepClusterDocuments}, bson.D{{Key: "finished_at", Value: -1}})
	if err != nil {
		return nil, err
	}
	if latest != nil {
		live["_id"] = bson.M{"$ne": latest.ID}
	}
	cursor, err := r.runs.collection.Find(ctx, live, options.Find().SetProjection(bson.M{"_id": 1}).SetSort(bson.D{{Key: "finished_at", Value: 1}}).SetLimit(limit))
	if err != nil {
		return nil, classify(ctx, "find runs with expired details", err)
	}
	var rows []struct {
		ID string `bson:"_id"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode runs with expired details", err)
	}
	expired := make([]string, 0, len(rows))
	for _, row := range rows {
		for _, name := range runDetailCollections {
			if _, err := r.database.Collection(name).DeleteMany(ctx, bson.M{"run_id": row.ID}); err != nil {
				return expired, classify(ctx, "delete expired "+name, err)
			}
		}
		if _, err := r.runs.collection.UpdateOne(ctx, bson.M{"_id": row.ID}, bson.M{"$set": bson.M{"details_expired_at": now}, "$inc": bson.M{"revision": 1}}); err != nil {
			return expired, classify(ctx, "mark expired run details", err)
		}
		expired = append(expired, row.ID)
	}
	return expired, nil
}
