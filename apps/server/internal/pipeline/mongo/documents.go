// Package pipelinemongo stores Backend-owned pipeline runs and reads Processor-written data.
package pipelinemongo

import (
	"context"
	"errors"
	"fmt"
	"regexp"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	documentsCollection    = "item_documents"
	itemsCollection        = "content_items"
	observationsCollection = "item_observations"
	// maxDetailObservations bounds the observation history returned with one document.
	maxDetailObservations = 50
)

// observationProjection excludes media, source-specific data and processor bookkeeping.
var observationProjection = bson.M{
	"_id": 1, "url": 1, "published_at": 1, "collected_at": 1, "content.title": 1, "content.text": 1,
	"content.tags": 1, "content.language": 1, "content.transcript": 1, "author": 1, "metrics": 1, "discovery": 1, "kafka": 1,
}

// DocumentRepository serves read-only queries over Processor-written collections.
type DocumentRepository struct {
	database     *mongo.Database
	documents    *mongo.Collection
	items        *mongo.Collection
	observations *mongo.Collection
}

// NewDocumentRepository binds the repository to a database without performing I/O.
func NewDocumentRepository(database *mongo.Database) (*DocumentRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &DocumentRepository{
		database:     database,
		documents:    database.Collection(documentsCollection),
		items:        database.Collection(itemsCollection),
		observations: database.Collection(observationsCollection),
	}, nil
}

// Summary returns collection sizes and per-version document counts.
func (r *DocumentRepository) Summary(ctx context.Context) (model.Summary, error) {
	var summary model.Summary
	var err error
	if summary.Observations, err = r.observations.EstimatedDocumentCount(ctx); err != nil {
		return summary, classify(ctx, "count observations", err)
	}
	if summary.Items, err = r.items.EstimatedDocumentCount(ctx); err != nil {
		return summary, classify(ctx, "count items", err)
	}
	pipeline := mongo.Pipeline{
		{{Key: "$group", Value: bson.M{
			"_id":        "$preprocessing_version",
			"documents":  bson.M{"$sum": 1},
			"empty_text": bson.M{"$sum": bson.M{"$cond": bson.A{"$flags.empty_text", 1, 0}}},
			"short_text": bson.M{"$sum": bson.M{"$cond": bson.A{"$flags.short_text", 1, 0}}},
		}}},
		{{Key: "$sort", Value: bson.M{"_id": 1}}},
	}
	cursor, err := r.documents.Aggregate(ctx, pipeline)
	if err != nil {
		return summary, classify(ctx, "aggregate document versions", err)
	}
	summary.Documents = []model.VersionCount{}
	if err := cursor.All(ctx, &summary.Documents); err != nil {
		return summary, classify(ctx, "decode document versions", err)
	}
	return summary, nil
}

// ListDocuments returns documents newest collected first, with optional filters.
func (r *DocumentRepository) ListDocuments(ctx context.Context, query model.DocumentListOptions) (model.Page[model.ItemDocument], error) {
	if err := model.ValidateDocumentListOptions(query); err != nil {
		return model.Page[model.ItemDocument]{}, err
	}
	filter := bson.M{}
	if query.Source != "" {
		filter["source"] = query.Source
	}
	if query.Version != "" {
		filter["preprocessing_version"] = query.Version
	}
	if query.Flag != "" {
		filter["flags."+query.Flag] = true
	}
	if query.RunID != "" {
		filter["built_by_run_id"] = query.RunID
	}
	if query.Search != "" {
		// Escaped literal match; the query length is bounded by validation.
		filter["analysis_text"] = bson.M{"$regex": regexp.QuoteMeta(query.Search), "$options": "i"}
	}
	sort := bson.D{{Key: "collected_at", Value: -1}, {Key: "_id", Value: 1}}
	return readPage[model.ItemDocument](ctx, r.documents, filter, sort, query.PageNumber, query.PageSize, "item documents")
}

// GetDocument returns a document with its item and the item's most recent observations.
func (r *DocumentRepository) GetDocument(ctx context.Context, id string) (model.DocumentDetail, error) {
	var detail model.DocumentDetail
	err := r.documents.FindOne(ctx, bson.M{"_id": id}).Decode(&detail.Document)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return detail, model.ErrDocumentNotFound
	}
	if err != nil {
		return detail, classify(ctx, "find item document", err)
	}
	var item model.ContentItem
	err = r.items.FindOne(ctx, bson.M{"_id": detail.Document.ContentItemID}).Decode(&item)
	switch {
	case err == nil:
		detail.Item = &item
	case !errors.Is(err, mongo.ErrNoDocuments):
		return detail, classify(ctx, "find content item", err)
	}
	cursor, err := r.observations.Find(ctx, bson.M{"content_item_id": detail.Document.ContentItemID},
		options.Find().SetProjection(observationProjection).SetSort(bson.D{{Key: "collected_at", Value: -1}}).SetLimit(maxDetailObservations))
	if err != nil {
		return detail, classify(ctx, "find observations", err)
	}
	detail.Observations = []model.Observation{}
	if err := cursor.All(ctx, &detail.Observations); err != nil {
		return detail, classify(ctx, "decode observations", err)
	}
	return detail, nil
}

// readPage counts and reads one sorted page of a collection.
// When filter is empty, EstimatedDocumentCount avoids a full index scan on large collections.
func readPage[T any](ctx context.Context, collection *mongo.Collection, filter bson.M, sort bson.D, number, size int64, name string) (model.Page[T], error) {
	var total int64
	var err error
	if len(filter) == 0 {
		total, err = collection.EstimatedDocumentCount(ctx)
	} else {
		total, err = collection.CountDocuments(ctx, filter)
	}
	if err != nil {
		return model.Page[T]{}, classify(ctx, "count "+name, err)
	}
	cursor, err := collection.Find(ctx, filter, options.Find().SetSort(sort).SetSkip((number-1)*size).SetLimit(size))
	if err != nil {
		return model.Page[T]{}, classify(ctx, "list "+name, err)
	}
	items := []T{}
	if err := cursor.All(ctx, &items); err != nil {
		return model.Page[T]{}, classify(ctx, "decode "+name, err)
	}
	return model.Page[T]{Items: items, TotalItems: total}, nil
}

// classify keeps context errors and maps transient driver failures to ErrDatabaseUnavailable.
func classify(ctx context.Context, operation string, err error) error {
	switch {
	case ctx.Err() != nil:
		return fmt.Errorf("%s: %w", operation, ctx.Err())
	case mongo.IsNetworkError(err), mongo.IsTimeout(err):
		return fmt.Errorf("%s: %w", operation, errors.Join(model.ErrDatabaseUnavailable, err))
	default:
		return fmt.Errorf("%s: %w", operation, err)
	}
}
