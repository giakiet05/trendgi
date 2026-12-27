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

const (
	crawlStatesCollection  = "scraper_crawl_states"
	queueSourcesCollection = "scraper_queue_sources"
	// queueSettingsCollection is apart from the queue state, which the queue replaces while it runs.
	queueSettingsCollection = "scraper_queue_settings"
	// crawlStateRetention drops states of targets that left the queue. Live targets are updated at least
	// every few days, so only removed seeds and expired keywords reach it.
	crawlStateRetention = 30 * 24 * time.Hour
)

// QueueRepository persists the crawl queue's per-target and per-source state.
type QueueRepository struct {
	states   *mongo.Collection
	sources  *mongo.Collection
	settings *mongo.Collection
	runs     *mongo.Collection
}

// NewQueueRepository binds the collections without performing database operations.
func NewQueueRepository(database *mongo.Database) (*QueueRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &QueueRepository{states: database.Collection(crawlStatesCollection), sources: database.Collection(queueSourcesCollection),
		settings: database.Collection(queueSettingsCollection), runs: database.Collection(runsCollection)}, nil
}

// EnsureQueueIndexes creates the source lookup and retention indexes of the crawl states.
func EnsureQueueIndexes(ctx context.Context, database *mongo.Database) error {
	if database == nil {
		return errors.New("MongoDB database is required")
	}
	_, err := database.Collection(crawlStatesCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "source", Value: 1}, {Key: "next_due_at", Value: 1}}, Options: options.Index().SetName("ix_crawl_state_source_due")},
		{Keys: bson.D{{Key: "updated_at", Value: 1}}, Options: options.Index().SetName("ttl_crawl_state_updated").
			SetExpireAfterSeconds(int32(crawlStateRetention / time.Second))},
	})
	if err != nil {
		return fmt.Errorf("ensure crawl queue indexes: %w", err)
	}
	return nil
}

// States returns every crawl state of a source by its ID.
func (r *QueueRepository) States(ctx context.Context, source model.Source) (map[string]model.CrawlState, error) {
	cursor, err := r.states.Find(ctx, bson.M{"source": source})
	if err != nil {
		return nil, classifyMongoError(ctx, "list crawl states", err)
	}
	var items []model.CrawlState
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classifyMongoError(ctx, "decode crawl states", err)
	}
	states := make(map[string]model.CrawlState, len(items))
	for _, item := range items {
		states[item.ID] = item
	}
	return states, nil
}

// SaveStates inserts or replaces crawl states; an empty list does nothing.
func (r *QueueRepository) SaveStates(ctx context.Context, states []model.CrawlState) error {
	if len(states) == 0 {
		return nil
	}
	writes := make([]mongo.WriteModel, 0, len(states))
	for _, state := range states {
		writes = append(writes, mongo.NewReplaceOneModel().SetFilter(bson.M{"_id": state.ID}).SetReplacement(state).SetUpsert(true))
	}
	if _, err := r.states.BulkWrite(ctx, writes, options.BulkWrite().SetOrdered(false)); err != nil {
		return classifyMongoError(ctx, "save crawl states", err)
	}
	return nil
}

// Source returns the queue state of a source; an unknown source returns a fresh state.
func (r *QueueRepository) Source(ctx context.Context, source model.Source) (model.SourceQueueState, error) {
	state := model.SourceQueueState{Source: source}
	err := r.sources.FindOne(ctx, bson.M{"_id": source}).Decode(&state)
	if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
		return state, classifyMongoError(ctx, "find queue source state", err)
	}
	return state, nil
}

// SaveSource inserts or replaces the queue state of a source.
func (r *QueueRepository) SaveSource(ctx context.Context, state model.SourceQueueState) error {
	if _, err := r.sources.ReplaceOne(ctx, bson.M{"_id": state.Source}, state, options.Replace().SetUpsert(true)); err != nil {
		return classifyMongoError(ctx, "save queue source state", err)
	}
	return nil
}

// ResumeSource clears the stop, the pauses and the failure counts of a source, leaving its pace.
func (r *QueueRepository) ResumeSource(ctx context.Context, source model.Source) error {
	update := bson.M{"$unset": bson.M{"stopped_at": "", "stop_reason": "", "paused_until": "", "keywords_paused_until": "", "blocked_search_runs": ""},
		"$set": bson.M{"failed_runs": 0, "blocked_runs": 0}}
	if _, err := r.sources.UpdateOne(ctx, bson.M{"_id": source}, update); err != nil {
		return classifyMongoError(ctx, "resume queue source", err)
	}
	return nil
}

// Settings returns the queue settings an admin saved for a source; without any, the revision is zero.
func (r *QueueRepository) Settings(ctx context.Context, source model.Source) (model.StoredQueueSettings, error) {
	settings := model.StoredQueueSettings{Source: source}
	err := r.settings.FindOne(ctx, bson.M{"_id": source}).Decode(&settings)
	if err != nil && !errors.Is(err, mongo.ErrNoDocuments) {
		return settings, classifyMongoError(ctx, "find queue settings", err)
	}
	return settings, nil
}

// SaveSettings replaces the saved values of a source when its stored revision still equals settings.Revision,
// and returns them with the next revision. A newer revision returns model.ErrConfigRevisionConflict.
func (r *QueueRepository) SaveSettings(ctx context.Context, settings model.StoredQueueSettings) (model.StoredQueueSettings, error) {
	expected := settings.Revision
	settings.Revision++
	if expected == 0 {
		_, err := r.settings.InsertOne(ctx, settings)
		if mongo.IsDuplicateKeyError(err) {
			return settings, model.ErrConfigRevisionConflict
		}
		if err != nil {
			return settings, classifyMongoError(ctx, "create queue settings", err)
		}
		return settings, nil
	}
	result, err := r.settings.ReplaceOne(ctx, bson.M{"_id": settings.Source, "revision": expected}, settings)
	if err != nil {
		return settings, classifyMongoError(ctx, "save queue settings", err)
	}
	if result.MatchedCount == 0 {
		return settings, model.ErrConfigRevisionConflict
	}
	return settings, nil
}

// Unsettled returns terminal runs of a source finished since the given time whose targets the queue has
// not rescheduled yet, oldest first.
func (r *QueueRepository) Unsettled(ctx context.Context, source model.Source, since time.Time) ([]model.ScraperRun, error) {
	cursor, err := r.runs.Find(ctx, bson.M{"source": source, "status": bson.M{"$nin": model.ActiveRunStatuses()},
		"queue_settled_at": bson.M{"$exists": false}, "finished_at": bson.M{"$gte": since}},
		options.Find().SetSort(bson.D{{Key: "finished_at", Value: 1}}))
	if err != nil {
		return nil, classifyMongoError(ctx, "list unsettled scraper runs", err)
	}
	var runs []model.ScraperRun
	if err := cursor.All(ctx, &runs); err != nil {
		return nil, classifyMongoError(ctx, "decode unsettled scraper runs", err)
	}
	return runs, nil
}

// FinishedSince returns the runs of a source finished at or after the given time, started by anyone, with
// only the fields needed to count their searches: identity, start, target kinds and target outcomes.
func (r *QueueRepository) FinishedSince(ctx context.Context, source model.Source, since time.Time) ([]model.ScraperRun, error) {
	cursor, err := r.runs.Find(ctx, bson.M{"source": source, "finished_at": bson.M{"$gte": since}},
		options.Find().SetProjection(bson.M{"started_at": 1, "input.targets.kind": 1, "target_results.kind": 1, "target_results.state": 1}))
	if err != nil {
		return nil, classifyMongoError(ctx, "list finished scraper runs", err)
	}
	var runs []model.ScraperRun
	if err := cursor.All(ctx, &runs); err != nil {
		return nil, classifyMongoError(ctx, "decode finished scraper runs", err)
	}
	return runs, nil
}

// MarkSettled records that the queue rescheduled a run's targets.
func (r *QueueRepository) MarkSettled(ctx context.Context, runID string, at time.Time) error {
	if _, err := r.runs.UpdateOne(ctx, bson.M{"_id": runID}, bson.M{"$set": bson.M{"queue_settled_at": at}}); err != nil {
		return classifyMongoError(ctx, "mark scraper run settled", err)
	}
	return nil
}
