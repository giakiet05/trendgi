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

// ResetCollection records analytics resets (v0.6 round 1).
const ResetCollection = "analytics_resets"

// DevToolsRepository resets Processing-derived analytics and measures the re-cluster window (dev mode only).
type DevToolsRepository struct {
	database *mongo.Database
}

// NewDevToolsRepository binds the repository to a database without I/O.
func NewDevToolsRepository(database *mongo.Database) (*DevToolsRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &DevToolsRepository{database: database}, nil
}

// liveScope matches documents without a namespace: live data.
var liveScope = bson.M{"$in": bson.A{nil, ""}}

// ResetAnalytics deletes Processing-derived analytics and records the reset.
//
// Live scope deletes topics and trends without a namespace, the rows that live runs wrote (by run_id), and
// the keyword proposals and manual actions of the deleted topics and trends. includeBacktests empties the
// collections for every namespace. Without a replica set there is no transaction: a failure part way leaves
// the remaining collections untouched and nothing recorded, so the reset can simply be repeated.
func (r *DevToolsRepository) ResetAnalytics(ctx context.Context, id string, includeBacktests bool, at time.Time) (model.AnalyticsReset, error) {
	filters := map[string]bson.M{}
	if includeBacktests {
		for _, name := range model.AnalyticsResetCollections {
			filters[name] = bson.M{}
		}
	} else {
		runIDs, err := r.distinct(ctx, runsCollection, bson.M{"parameters.topic_namespace": liveScope})
		if err != nil {
			return model.AnalyticsReset{}, err
		}
		topicIDs, err := r.distinct(ctx, "topics", bson.M{"namespace": liveScope})
		if err != nil {
			return model.AnalyticsReset{}, err
		}
		trendIDs, err := r.distinct(ctx, "trends", bson.M{"namespace": liveScope})
		if err != nil {
			return model.AnalyticsReset{}, err
		}
		byRun := bson.M{"run_id": bson.M{"$in": runIDs}}
		filters = map[string]bson.M{
			"topics": {"namespace": liveScope}, "trends": {"namespace": liveScope},
			"topic_assignments": byRun, "topic_observations": byRun, "topic_analyses": byRun, "trend_observations": byRun, "trend_analyses": byRun, "run_clusters": byRun, "run_cluster_maps": byRun, "run_documents": byRun,
			"keyword_proposals": {"topic_id": bson.M{"$in": topicIDs}},
			"manual_actions":    {"subject_id": bson.M{"$in": append(topicIDs, trendIDs...)}},
		}
	}
	reset := model.AnalyticsReset{ID: id, At: at, IncludeBacktests: includeBacktests, Deleted: map[string]int64{}}
	for _, name := range model.AnalyticsResetCollections {
		result, err := r.database.Collection(name).DeleteMany(ctx, filters[name])
		if err != nil {
			return model.AnalyticsReset{}, classify(ctx, "reset "+name, err)
		}
		reset.Deleted[name] = result.DeletedCount
	}
	if _, err := r.database.Collection(ResetCollection).InsertOne(ctx, reset); err != nil {
		return model.AnalyticsReset{}, classify(ctx, "record analytics reset", err)
	}
	return reset, nil
}

// distinct returns the _id values of a collection matching filter.
func (r *DevToolsRepository) distinct(ctx context.Context, collection string, filter bson.M) (bson.A, error) {
	var ids bson.A
	if err := r.database.Collection(collection).Distinct(ctx, "_id", filter).Decode(&ids); err != nil {
		return nil, classify(ctx, "list "+collection+" ids", err)
	}
	if ids == nil {
		ids = bson.A{}
	}
	return ids, nil
}

// LatestResetAt returns the time of the newest reset, or nil when none happened.
func (r *DevToolsRepository) LatestResetAt(ctx context.Context) (*time.Time, error) {
	var reset model.AnalyticsReset
	err := r.database.Collection(ResetCollection).FindOne(ctx, bson.M{}, options.FindOne().SetSort(bson.D{{Key: "at", Value: -1}})).Decode(&reset)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classify(ctx, "find latest analytics reset", err)
	}
	at := reset.At.UTC()
	return &at, nil
}

// ListResets returns the newest analytics resets first, at most limit.
func (r *DevToolsRepository) ListResets(ctx context.Context, limit int64) ([]model.AnalyticsReset, error) {
	cursor, err := r.database.Collection(ResetCollection).Find(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "at", Value: -1}}).SetLimit(limit))
	if err != nil {
		return nil, classify(ctx, "list analytics resets", err)
	}
	resets := []model.AnalyticsReset{}
	if err := cursor.All(ctx, &resets); err != nil {
		return nil, classify(ctx, "decode analytics resets", err)
	}
	for i := range resets {
		resets[i].At = resets[i].At.UTC()
	}
	return resets, nil
}

// ReclusterWindow measures the documents a re-cluster at T would see: those of the version the Processor
// selects (recorded by the latest pipeline run; the newest stored version before any run recorded one).
//
// Parameters:
//   - at: T, or nil for the newest publication time of that version not after now.
//   - now: current time, the upper bound when at is nil.
//
// Returns the preview; WindowHours is 0 when no document of the version is published in the 90 days before T.
func (r *DevToolsRepository) ReclusterWindow(ctx context.Context, at *time.Time, now time.Time) (model.ReclusterPreview, error) {
	documents := r.database.Collection(documentsCollection)
	stored, err := r.storedVersions(ctx)
	if err != nil {
		return model.ReclusterPreview{}, err
	}
	version, err := r.processorVersion(ctx, stored)
	if err != nil {
		return model.ReclusterPreview{}, err
	}
	preview := model.ReclusterPreview{PreprocessingVersion: version, StoredVersions: stored, EvaluatedAt: now}
	if version == "" {
		return preview, nil
	}
	if at != nil {
		preview.EvaluatedAt = at.UTC()
	} else {
		latest, err := r.publishedEdge(ctx, bson.M{"preprocessing_version": version, "published_at": bson.M{"$lte": now}}, -1)
		if err != nil {
			return model.ReclusterPreview{}, err
		}
		if latest != nil {
			preview.EvaluatedAt = *latest
		}
	}
	earliest, err := r.publishedEdge(ctx, bson.M{"preprocessing_version": version, "published_at": bson.M{
		"$gte": preview.EvaluatedAt.Add(-model.MaxReclusterWindowHours * time.Hour), "$lte": preview.EvaluatedAt}}, 1)
	if err != nil || earliest == nil {
		return preview, err
	}
	preview.Earliest = earliest
	preview.WindowHours = min(model.MaxReclusterWindowHours, int(preview.EvaluatedAt.Sub(*earliest).Hours())+1)
	window := bson.M{"preprocessing_version": version, "published_at": bson.M{"$gte": preview.EvaluatedAt.Add(-time.Duration(preview.WindowHours) * time.Hour), "$lte": preview.EvaluatedAt}}
	if preview.Documents, err = documents.CountDocuments(ctx, window); err != nil {
		return model.ReclusterPreview{}, classify(ctx, "count re-cluster documents", err)
	}
	// One distinct over the embeddings beats a $lookup per document: document_id has no index of its own.
	var embedded bson.A
	if err := r.database.Collection("document_embeddings").Distinct(ctx, "document_id", bson.M{}).Decode(&embedded); err != nil {
		return model.ReclusterPreview{}, classify(ctx, "list embedded documents", err)
	}
	vectors := make(map[string]struct{}, len(embedded))
	for _, id := range embedded {
		if text, ok := id.(string); ok {
			vectors[text] = struct{}{}
		}
	}
	cursor, err := documents.Find(ctx, window, options.Find().SetProjection(bson.M{"_id": 1}))
	if err != nil {
		return model.ReclusterPreview{}, classify(ctx, "list re-cluster documents", err)
	}
	defer func() { _ = cursor.Close(ctx) }()
	for cursor.Next(ctx) {
		var row struct {
			ID string `bson:"_id"`
		}
		if err := cursor.Decode(&row); err != nil {
			return model.ReclusterPreview{}, classify(ctx, "decode re-cluster document", err)
		}
		if _, ok := vectors[row.ID]; !ok {
			preview.MissingVectors++
		}
	}
	if err := cursor.Err(); err != nil {
		return model.ReclusterPreview{}, classify(ctx, "read re-cluster documents", err)
	}
	return preview, nil
}

// storedVersions counts stored documents per preprocessing version.
func (r *DevToolsRepository) storedVersions(ctx context.Context) (map[string]int64, error) {
	cursor, err := r.database.Collection(documentsCollection).Aggregate(ctx, mongo.Pipeline{
		{{Key: "$group", Value: bson.M{"_id": "$preprocessing_version", "documents": bson.M{"$sum": 1}}}}})
	if err != nil {
		return nil, classify(ctx, "count documents per version", err)
	}
	var rows []struct {
		Version   string `bson:"_id"`
		Documents int64  `bson:"documents"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode documents per version", err)
	}
	versions := make(map[string]int64, len(rows))
	for _, row := range rows {
		versions[row.Version] = row.Documents
	}
	return versions, nil
}

// processorVersion returns the preprocessing version of the newest run that recorded one, or the newest
// stored version when no run did; empty when there is neither.
func (r *DevToolsRepository) processorVersion(ctx context.Context, stored map[string]int64) (string, error) {
	var run struct {
		Version string `bson:"preprocessing_version"`
	}
	err := r.database.Collection(runsCollection).FindOne(ctx, bson.M{"preprocessing_version": bson.M{"$nin": bson.A{nil, ""}}},
		options.FindOne().SetSort(bson.D{{Key: "requested_at", Value: -1}}).SetProjection(bson.M{"preprocessing_version": 1})).Decode(&run)
	if err == nil {
		return run.Version, nil
	}
	if !errors.Is(err, mongo.ErrNoDocuments) {
		return "", classify(ctx, "find the processor preprocessing version", err)
	}
	newest := ""
	for version := range stored {
		newest = max(newest, version)
	}
	return newest, nil
}

// publishedEdge returns the oldest (direction 1) or newest (-1) publication time matching filter.
func (r *DevToolsRepository) publishedEdge(ctx context.Context, filter bson.M, direction int) (*time.Time, error) {
	var row struct {
		PublishedAt time.Time `bson:"published_at"`
	}
	err := r.database.Collection(documentsCollection).FindOne(ctx, filter,
		options.FindOne().SetSort(bson.D{{Key: "published_at", Value: direction}}).SetProjection(bson.M{"published_at": 1})).Decode(&row)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, fmt.Errorf("find document publication edge: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	at := row.PublishedAt.UTC()
	return &at, nil
}
