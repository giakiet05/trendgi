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

const runsCollection = "pipeline_runs"

// RunRepository persists Backend-owned pipeline runs with optimistic concurrency.
type RunRepository struct{ collection *mongo.Collection }

// NewRunRepository binds the repository without performing I/O.
func NewRunRepository(database *mongo.Database) (*RunRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &RunRepository{collection: database.Collection(runsCollection)}, nil
}

// EnsureRunIndexes creates the command, single-active-run and history indexes.
func EnsureRunIndexes(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	_, err := database.Collection(runsCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "command_id", Value: 1}}, Options: options.Index().SetName("uq_pipeline_command").SetUnique(true)},
		// Every run stores lock="pipeline"; uniqueness among unfinished runs admits one active pipeline.
		{Keys: bson.D{{Key: "lock", Value: 1}}, Options: options.Index().SetName("uq_active_pipeline").SetUnique(true).
			SetPartialFilterExpression(bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}})},
		{Keys: bson.D{{Key: "requested_at", Value: -1}, {Key: "_id", Value: 1}}, Options: options.Index().SetName("ix_pipeline_requested")},
		{Keys: bson.D{{Key: "kind", Value: 1}, {Key: "status", Value: 1}, {Key: "finished_at", Value: -1}}, Options: options.Index().SetName("ix_pipeline_kind_status")},
		// One scheduled run per kind and slot, so a restarted server never repeats a slot.
		{Keys: bson.D{{Key: "kind", Value: 1}, {Key: "scheduled_for", Value: 1}}, Options: options.Index().SetName("uq_pipeline_scheduled_slot").SetUnique(true).
			SetPartialFilterExpression(bson.M{"scheduled_for": bson.M{"$type": "date"}})},
	})
	if err != nil {
		return fmt.Errorf("ensure pipeline run indexes: %w", err)
	}
	return nil
}

// legacyIngestStep is the stored name of STORE_OBSERVATIONS before ADR-0013 renamed it.
const legacyIngestStep model.StepName = "INGEST"

// MigrateStepNames renames stored INGEST steps to STORE_OBSERVATIONS during an
// offline maintenance window. Retired steps such as DISCOVER_TOPICS stay as history.
//
// It refuses to run while any pipeline run is unfinished, because the tracker
// would otherwise dispatch the old step name; the caller must stop backend writes
// first. Re-running it is a no-op.
//
// Returns the number of runs modified, or an error when MongoDB fails or a run is still active.
func MigrateStepNames(ctx context.Context, database *mongo.Database) (int64, error) {
	if database == nil {
		return 0, errors.New("MongoDB database is required")
	}
	collection := database.Collection(runsCollection)
	active, err := collection.CountDocuments(ctx, bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}})
	if err != nil {
		return 0, fmt.Errorf("check active pipeline runs before step name migration: %w", err)
	}
	if active != 0 {
		return 0, errors.New("pipeline step name migration requires no unfinished pipeline runs and stopped backend writes")
	}
	result, err := collection.UpdateMany(ctx, bson.M{"steps.name": legacyIngestStep},
		bson.M{"$set": bson.M{"steps.$[step].name": model.StepStoreObservations}},
		options.UpdateMany().SetArrayFilters([]any{bson.M{"step.name": legacyIngestStep}}))
	if err != nil {
		return 0, fmt.Errorf("rename pipeline ingest steps: %w", err)
	}
	return result.ModifiedCount, nil
}

// Create inserts a run, or returns the run already created for the same command ID.
//
// Returns:
//   - the stored run and true when newly created;
//   - the existing run and false for a replayed command ID;
//   - ErrRunAlreadyActive when another unfinished run holds the lock.
func (r *RunRepository) Create(ctx context.Context, run model.PipelineRun) (model.PipelineRun, bool, error) {
	_, err := r.collection.InsertOne(ctx, run)
	if err == nil {
		return run, true, nil
	}
	if !mongo.IsDuplicateKeyError(err) {
		return model.PipelineRun{}, false, classify(ctx, "create pipeline run", err)
	}
	existing, lookupErr := r.find(ctx, bson.M{"command_id": run.CommandID})
	if lookupErr == nil {
		return existing, false, nil
	}
	if !errors.Is(lookupErr, model.ErrRunNotFound) {
		return model.PipelineRun{}, false, lookupErr
	}
	return model.PipelineRun{}, false, model.ErrRunAlreadyActive
}

// FindScheduled returns the run of one kind that served a schedule slot, or nil when none exists.
func (r *RunRepository) FindScheduled(ctx context.Context, kind model.Kind, slot time.Time) (*model.PipelineRun, error) {
	run, err := r.find(ctx, bson.M{"kind": kind, "scheduled_for": slot.UTC()})
	if errors.Is(err, model.ErrRunNotFound) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	return &run, nil
}

// FindByID returns one run.
func (r *RunRepository) FindByID(ctx context.Context, id string) (model.PipelineRun, error) {
	return r.find(ctx, bson.M{"_id": id})
}

// find returns the first run matching filter or ErrRunNotFound.
func (r *RunRepository) find(ctx context.Context, filter bson.M) (model.PipelineRun, error) {
	var run model.PipelineRun
	err := r.collection.FindOne(ctx, filter).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return run, model.ErrRunNotFound
	}
	if err != nil {
		return run, classify(ctx, "find pipeline run", err)
	}
	return run, nil
}

// findOptional returns the newest run matching filter, or nil.
func (r *RunRepository) findOptional(ctx context.Context, filter bson.M, sort bson.D) (*model.PipelineRun, error) {
	var run model.PipelineRun
	err := r.collection.FindOne(ctx, filter, options.FindOne().SetSort(sort)).Decode(&run)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classify(ctx, "find pipeline run", err)
	}
	return &run, nil
}

// WorkedTimes returns how long the steps of each run ran, reading only their timestamps; missing runs are absent.
func (r *RunRepository) WorkedTimes(ctx context.Context, ids []string) (map[string]model.Worked, error) {
	projection := bson.M{"steps.attempts.status": 1, "steps.attempts.started_at": 1, "steps.attempts.finished_at": 1}
	cursor, err := r.collection.Find(ctx, bson.M{"_id": bson.M{"$in": ids}}, options.Find().SetProjection(projection))
	if err != nil {
		return nil, classify(ctx, "read run times", err)
	}
	var runs []model.PipelineRun
	if err := cursor.All(ctx, &runs); err != nil {
		return nil, classify(ctx, "decode run times", err)
	}
	times := make(map[string]model.Worked, len(runs))
	for _, run := range runs {
		times[run.ID] = model.WorkedTime(run.Steps)
	}
	return times, nil
}

// Latest returns the newest run.
func (r *RunRepository) Latest(ctx context.Context) (*model.PipelineRun, error) {
	return r.findOptional(ctx, bson.M{}, bson.D{{Key: "requested_at", Value: -1}})
}

// Active returns the unfinished run, if any.
func (r *RunRepository) Active(ctx context.Context) (*model.PipelineRun, error) {
	return r.findOptional(ctx, bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}}, bson.D{{Key: "requested_at", Value: -1}})
}

// LatestCompletedIngest returns the newest COMPLETED INGEST run (its sealed offsets seed the next run).
func (r *RunRepository) LatestCompletedIngest(ctx context.Context) (*model.PipelineRun, error) {
	return r.findOptional(ctx, bson.M{"kind": model.KindIngest, "status": model.RunCompleted}, bson.D{{Key: "finished_at", Value: -1}})
}

// LatestEvaluatedAt returns the newest evaluation time of a COMPLETED run that evaluated trends in a topic
// namespace ("" for live runs, or a backtest series name). since, when set, ignores runs that finished at or
// before it (an analytics reset, v0.6 round 1).
func (r *RunRepository) LatestEvaluatedAt(ctx context.Context, namespace string, since *time.Time) (*time.Time, error) {
	var scope any
	if namespace != "" {
		scope = namespace
	}
	filter := bson.M{"status": model.RunCompleted, "steps.name": model.StepUpdateTrends,
		"sealed.evaluated_at": bson.M{"$ne": nil}, "parameters.topic_namespace": scope}
	if since != nil {
		filter["finished_at"] = bson.M{"$gt": *since}
	}
	run, err := r.findOptional(ctx, filter, bson.D{{Key: "sealed.evaluated_at", Value: -1}})
	if err != nil || run == nil {
		return nil, err
	}
	return run.Sealed.EvaluatedAt, nil
}

// ListActive returns unfinished runs for the tracker.
func (r *RunRepository) ListActive(ctx context.Context) ([]model.PipelineRun, error) {
	cursor, err := r.collection.Find(ctx, bson.M{"status": bson.M{"$in": model.ActiveRunStatuses()}}, options.Find().SetSort(bson.D{{Key: "requested_at", Value: 1}}))
	if err != nil {
		return nil, classify(ctx, "list active pipeline runs", err)
	}
	runs := []model.PipelineRun{}
	if err := cursor.All(ctx, &runs); err != nil {
		return nil, classify(ctx, "decode active pipeline runs", err)
	}
	return runs, nil
}

// List returns runs newest first.
func (r *RunRepository) List(ctx context.Context, query model.RunListOptions) (model.Page[model.PipelineRun], error) {
	if err := model.ValidateRunListOptions(query); err != nil {
		return model.Page[model.PipelineRun]{}, err
	}
	filter := bson.M{}
	if query.Kind != "" {
		filter["kind"] = query.Kind
	}
	if query.Status != "" {
		filter["status"] = query.Status
	}
	return readPage[model.PipelineRun](ctx, r.collection, filter, bson.D{{Key: "requested_at", Value: -1}, {Key: "_id", Value: 1}}, query.PageNumber, query.PageSize, "pipeline runs")
}

// Save replaces a run when its revision is unchanged and returns it with the next revision.
//
// Returns ErrControlConflict when another writer changed the run first; callers reload and retry.
func (r *RunRepository) Save(ctx context.Context, run model.PipelineRun) (model.PipelineRun, error) {
	expected := run.Revision
	run.Revision++
	result, err := r.collection.ReplaceOne(ctx, bson.M{"_id": run.ID, "revision": expected}, run)
	if err != nil {
		return run, classify(ctx, "save pipeline run", err)
	}
	if result.MatchedCount == 0 {
		return run, model.ErrControlConflict
	}
	return run, nil
}

// RequestControl records a user action with compare-and-set on the control revision.
//
// Replaying the action that produced `expected+1` returns the run unchanged, so a
// lost HTTP response can be retried safely.
func (r *RunRepository) RequestControl(ctx context.Context, id string, expected int64, action string, now time.Time) (model.PipelineRun, error) {
	for {
		run, err := r.FindByID(ctx, id)
		if err != nil {
			return run, err
		}
		if run.ControlRevision == expected+1 && run.ControlAction == action {
			return run, nil
		}
		if run.ControlRevision != expected {
			return run, model.ErrControlConflict
		}
		status, err := model.ControlTransition(run.Status, action)
		if err != nil {
			return run, err
		}
		run.Status, run.ControlRevision, run.ControlAction, run.ControlRequestedAt, run.UpdatedAt = status, expected+1, action, &now, now
		if action == model.ActionRetry {
			run.Error, run.FinishedAt = nil, nil
		}
		saved, err := r.Save(ctx, run)
		if errors.Is(err, model.ErrControlConflict) {
			continue
		}
		if mongo.IsDuplicateKeyError(err) {
			// A retried run re-enters the active set; another active run blocks it.
			return run, model.ErrRunAlreadyActive
		}
		return saved, err
	}
}
