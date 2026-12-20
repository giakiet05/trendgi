package scrapermongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const runsCollection = "scraper_runs"

// RunRepository persists command identity and compare-and-set execution progress.
type RunRepository struct{ collection *mongo.Collection }

// NewRunRepository binds the collection without performing database operations.
func NewRunRepository(database *mongo.Database) (*RunRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &RunRepository{collection: database.Collection(runsCollection)}, nil
}

// FindByID returns one run or the domain not-found/dependency error.
func (r *RunRepository) FindByID(ctx context.Context, id string) (model.ScraperRun, error) {
	return r.find(ctx, bson.M{"_id": id})
}

// FindByCommandID returns the durable idempotency result across process restarts.
func (r *RunRepository) FindByCommandID(ctx context.Context, commandID string) (model.ScraperRun, error) {
	return r.find(ctx, bson.M{"command_id": commandID})
}

// find maps a single-document lookup without hiding network or context failures.
func (r *RunRepository) find(ctx context.Context, filter bson.M) (model.ScraperRun, error) {
	var run model.ScraperRun
	err := r.collection.FindOne(ctx, filter).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return run, model.ErrScraperRunNotFound
	}
	if err != nil {
		return run, classifyMongoError(ctx, "find scraper run", err)
	}
	return run, nil
}

// Create inserts atomically; racing identical commands return the original run.
// The partial source index prevents simultaneous active runs across processes.
func (r *RunRepository) Create(ctx context.Context, run model.ScraperRun) (model.ScraperRun, bool, error) {
	_, err := r.collection.InsertOne(ctx, run)
	if err == nil {
		return run, true, nil
	}
	if mongo.IsDuplicateKeyError(err) {
		existing, lookupErr := r.FindByCommandID(ctx, run.CommandID)
		if lookupErr == nil {
			return existing, false, nil
		}
		if !errors.Is(lookupErr, model.ErrScraperRunNotFound) {
			return model.ScraperRun{}, false, lookupErr
		}
		active, activeErr := r.find(ctx, bson.M{"source": run.Source, "status": bson.M{"$in": model.ActiveRunStatuses()}})
		if activeErr == nil && active.ID != "" {
			return model.ScraperRun{}, false, model.ErrScraperRunAlreadyActive
		}
		if !errors.Is(activeErr, model.ErrScraperRunNotFound) {
			return model.ScraperRun{}, false, activeErr
		}
	}
	return model.ScraperRun{}, false, classifyMongoError(ctx, "create scraper run", err)
}

// FindScheduled returns the run that served one schedule slot of a source, or ErrScraperRunNotFound.
func (r *RunRepository) FindScheduled(ctx context.Context, source model.Source, slot time.Time) (model.ScraperRun, error) {
	return r.find(ctx, bson.M{"source": source, "scheduled_for": slot.UTC()})
}

// SaveProgress updates only mutable metadata at the expected revision.
// A concurrent update wins without allowing stale snapshots to regress its state.
func (r *RunRepository) SaveProgress(ctx context.Context, run model.ScraperRun) (model.ScraperRun, error) {
	var updated model.ScraperRun
	err := r.collection.FindOneAndUpdate(ctx, bson.M{"_id": run.ID, "revision": run.Revision}, bson.M{
		"$set": bson.M{"scraper_poll_id": run.ScraperPollID, "status": run.Status, "health_status": run.HealthStatus,
			"snapshot_revision": run.SnapshotRevision, "acknowledged_control_revision": run.AcknowledgedControlRevision,
			"started_at": run.StartedAt, "finished_at": run.FinishedAt, "paused_at": run.PausedAt, "paused_duration_ms": run.PausedDurationMs,
			"counts": run.Counts, "error": run.Error, "updated_at": run.UpdatedAt},
		"$inc": bson.M{"revision": 1},
	}, options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&updated)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return r.FindByID(ctx, run.ID)
	}
	if err != nil {
		return updated, classifyMongoError(ctx, "update scraper run progress", err)
	}
	return updated, nil
}

// ListActive returns the at-most-four source runs needing reconciliation.
func (r *RunRepository) ListActive(ctx context.Context) ([]model.ScraperRun, error) {
	return r.read(ctx, bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}}, options.Find().SetSort(bson.D{{Key: "requested_at", Value: 1}}))
}

// List returns a stable page; totals may change between the count and page reads.
func (r *RunRepository) List(ctx context.Context, query model.RunListOptions) (model.RunPage, error) {
	if err := model.ValidateRunListOptions(query); err != nil {
		return model.RunPage{}, err
	}
	filter := bson.M{}
	if query.Source != nil {
		filter["source"] = *query.Source
	}
	if len(query.Statuses) > 0 {
		filter["status"] = bson.M{"$in": query.Statuses}
	}
	if query.Trigger != nil {
		filter["trigger"] = *query.Trigger
	}
	total, err := r.collection.CountDocuments(ctx, filter)
	if err != nil {
		return model.RunPage{}, classifyMongoError(ctx, "count scraper runs", err)
	}
	direction := 1
	if query.Descending {
		direction = -1
	}
	items, err := r.read(ctx, filter, options.Find().SetSort(bson.D{{Key: query.Sort, Value: direction}, {Key: "_id", Value: 1}}).SetSkip((query.PageNumber-1)*query.PageSize).SetLimit(query.PageSize))
	return model.RunPage{Items: items, TotalItems: total}, err
}

// read decodes a bounded query and lets cursor.All close the cursor on all paths.
func (r *RunRepository) read(ctx context.Context, filter bson.M, options *options.FindOptionsBuilder) ([]model.ScraperRun, error) {
	cursor, err := r.collection.Find(ctx, filter, options)
	if err != nil {
		return nil, classifyMongoError(ctx, "list scraper runs", err)
	}
	items := make([]model.ScraperRun, 0)
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classifyMongoError(ctx, "decode scraper runs", err)
	}
	return items, nil
}

// RequestControl durably accepts one ordered intent using the run revision as CAS.
// Same-action retries replay; stale revisions and terminal transitions conflict.
func (r *RunRepository) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.ScraperRun, error) {
	for {
		run, err := r.FindByID(ctx, id)
		if err != nil {
			return run, err
		}
		if run.ControlRevision == expected+1 && run.ControlAction == action {
			return run, nil
		}
		if run.Status == model.RunCancelRequested && action == "cancel" && expected == run.ControlRevision {
			return run, nil
		}
		if run.ControlRevision != expected {
			return run, model.ErrControlConflict
		}
		status, err := model.ControlTransition(run.Status, action)
		if err != nil {
			return run, err
		}
		var updated model.ScraperRun
		err = r.collection.FindOneAndUpdate(ctx, bson.M{"_id": id, "revision": run.Revision}, bson.M{
			"$set": bson.M{"control_revision": expected + 1, "control_action": action, "control_requested_at": now, "status": status, "updated_at": now},
			"$inc": bson.M{"revision": 1},
		}, options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&updated)
		if errors.Is(err, mongo.ErrNoDocuments) {
			continue
		}
		if err != nil {
			return run, classifyMongoError(ctx, "request scraper control", err)
		}
		return updated, nil
	}
}
