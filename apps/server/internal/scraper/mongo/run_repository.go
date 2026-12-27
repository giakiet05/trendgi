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
			"counts": run.Counts, "error": run.Error, "target_results": run.TargetResults, "updated_at": run.UpdatedAt},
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
	filter, err := runFilter(query)
	if err != nil {
		return model.RunPage{}, err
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

// runFilter builds the MongoDB filter shared by the run list and the day sums.
func runFilter(query model.RunListOptions) (bson.M, error) {
	filter := bson.M{}
	if query.Source != nil {
		filter["source"] = *query.Source
	}
	if len(query.Statuses) > 0 {
		filter["status"] = bson.M{"$in": query.Statuses}
	}
	if query.Trigger != nil {
		switch *query.Trigger {
		case model.TriggerQueue:
			filter["queued"] = true
		case model.TriggerScheduled:
			filter["trigger"], filter["queued"] = model.TriggerScheduled, bson.M{"$ne": true}
		default:
			filter["trigger"] = *query.Trigger
		}
	}
	if query.Day != "" {
		start, end, err := model.RunDayBounds(query.Day)
		if err != nil {
			return nil, err
		}
		filter["requested_at"] = bson.M{"$gte": start, "$lt": end}
	}
	return filter, nil
}

// ListDays sums matching runs by local calendar day and source, newest day first; the sort option is ignored.
func (r *RunRepository) ListDays(ctx context.Context, query model.RunListOptions) (model.RunDayPage, error) {
	if err := model.ValidateRunListOptions(query); err != nil {
		return model.RunDayPage{}, err
	}
	filter, err := runFilter(query)
	if err != nil {
		return model.RunDayPage{}, err
	}
	countStatus := func(statuses ...model.RunStatus) bson.M {
		return bson.M{"$sum": bson.M{"$cond": bson.A{bson.M{"$in": bson.A{"$status", statuses}}, 1, 0}}}
	}
	queued := bson.M{"$eq": bson.A{"$queued", true}}
	countIf := func(condition bson.M) bson.M {
		return bson.M{"$sum": bson.M{"$cond": bson.A{condition, 1, 0}}}
	}
	duration := bson.M{"$max": bson.A{0, bson.M{"$subtract": bson.A{
		bson.M{"$subtract": bson.A{"$finished_at", "$started_at"}}, bson.M{"$ifNull": bson.A{"$paused_duration_ms", 0}}}}}}
	finished := bson.M{"$and": bson.A{bson.M{"$eq": bson.A{bson.M{"$type": "$started_at"}, "date"}}, bson.M{"$eq": bson.A{bson.M{"$type": "$finished_at"}, "date"}}}}
	cursor, err := r.collection.Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: filter}},
		{{Key: "$group", Value: bson.M{
			"_id":  bson.M{"day": bson.M{"$dateToString": bson.M{"date": "$requested_at", "format": "%Y-%m-%d", "timezone": model.RunDayTimezone}}, "source": "$source"},
			"runs": bson.M{"$sum": 1}, "active": countStatus(model.ActiveRunStatuses()...), "completed": countStatus(model.RunCompleted),
			"failed": countStatus(model.RunFailed), "cancelled": countStatus(model.RunCancelled), "unknown": countStatus(model.RunUnknown),
			"manual": countIf(bson.M{"$eq": bson.A{"$trigger", model.TriggerManual}}), "queued": countIf(queued),
			"scheduled":         countIf(bson.M{"$and": bson.A{bson.M{"$eq": bson.A{"$trigger", model.TriggerScheduled}}, bson.M{"$not": bson.A{queued}}}}),
			"targets_requested": bson.M{"$sum": "$counts.targets_requested"}, "targets_failed": bson.M{"$sum": "$counts.targets_failed"},
			"targets_not_attempted": bson.M{"$sum": "$counts.targets_not_attempted"}, "items_published": bson.M{"$sum": "$counts.items_published"},
			"last_requested_at": bson.M{"$max": "$requested_at"}, "duration_ms": bson.M{"$sum": bson.M{"$cond": bson.A{finished, duration, 0}}},
		}}},
		{{Key: "$set", Value: bson.M{"day": "$_id.day", "source": "$_id.source"}}},
		{{Key: "$sort", Value: bson.D{{Key: "day", Value: -1}, {Key: "source", Value: 1}}}},
		{{Key: "$facet", Value: bson.M{
			"items": bson.A{bson.M{"$skip": (query.PageNumber - 1) * query.PageSize}, bson.M{"$limit": query.PageSize}},
			"total": bson.A{bson.M{"$count": "count"}},
		}}},
	})
	if err != nil {
		return model.RunDayPage{}, classifyMongoError(ctx, "sum scraper runs by day", err)
	}
	var facets []struct {
		Items []model.RunDay `bson:"items"`
		Total []struct {
			Count int64 `bson:"count"`
		} `bson:"total"`
	}
	if err := cursor.All(ctx, &facets); err != nil {
		return model.RunDayPage{}, classifyMongoError(ctx, "decode scraper run days", err)
	}
	page := model.RunDayPage{Items: []model.RunDay{}}
	if len(facets) == 1 && len(facets[0].Total) == 1 {
		page.Items, page.TotalItems = facets[0].Items, facets[0].Total[0].Count
	}
	return page, nil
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
