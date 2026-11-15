package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const keywordsCollection = "scraper_keywords"

// FindActive returns every active source keyword in stable ID order.
func (r *KeywordRepository) FindActive(ctx context.Context, source model.Source) ([]model.ScraperKeyword, error) {
	cursor, err := r.collection.Find(ctx, bson.M{"source": source, "is_active": true}, options.Find().SetSort(bson.D{{Key: "_id", Value: 1}}))
	if err != nil {
		return nil, classifyMongoError(ctx, "find active keywords", err)
	}
	items := make([]model.ScraperKeyword, 0)
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classifyMongoError(ctx, "decode active keywords", err)
	}
	return items, nil
}

// FindByQuery returns the keyword of a source with exactly this normalized query.
// A missing keyword returns ErrKeywordNotFound.
func (r *KeywordRepository) FindByQuery(ctx context.Context, source model.Source, query string) (model.ScraperKeyword, error) {
	var keyword model.ScraperKeyword
	err := r.collection.FindOne(ctx, bson.M{"source": source, "query": query}).Decode(&keyword)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyMongoError(ctx, "find keyword by query", err)
	}
	return keyword, nil
}

// KeywordRepository implements source-local keyword persistence in MongoDB.
type KeywordRepository struct {
	collection *mongo.Collection
}

var _ service.KeywordRepository = (*KeywordRepository)(nil)

// NewKeywordRepository binds the collection without I/O; nil databases fail.
func NewKeywordRepository(database *mongo.Database) (*KeywordRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &KeywordRepository{collection: database.Collection(keywordsCollection)}, nil
}

// List returns a stable page and a separate total, which may change during writes.
func (r *KeywordRepository) List(ctx context.Context, source model.Source, query model.KeywordListOptions) (model.KeywordPage, error) {
	if err := model.ValidateKeywordListOptions(query); err != nil {
		return model.KeywordPage{}, err
	}
	filter := bson.M{"source": source}
	if query.IsActive != nil {
		filter["is_active"] = *query.IsActive
	}
	if query.Origin != nil {
		filter["origin.type"] = *query.Origin
	}
	total, err := r.collection.CountDocuments(ctx, filter)
	if err != nil {
		return model.KeywordPage{}, classifyMongoError(ctx, "count keywords", err)
	}
	direction := 1
	if query.Descending {
		direction = -1
	}
	cursor, err := r.collection.Find(ctx, filter, options.Find().
		SetSort(bson.D{{Key: string(query.Sort), Value: direction}, {Key: "_id", Value: 1}}).
		SetSkip((query.PageNumber-1)*query.PageSize).SetLimit(query.PageSize))
	if err != nil {
		return model.KeywordPage{}, classifyMongoError(ctx, "list keywords", err)
	}
	items := make([]model.ScraperKeyword, 0)
	if err := cursor.All(ctx, &items); err != nil {
		return model.KeywordPage{}, classifyMongoError(ctx, "decode keyword page", err)
	}
	return model.KeywordPage{Items: items, TotalItems: total}, nil
}

// Create inserts one keyword; the source/query index prevents racing duplicates.
func (r *KeywordRepository) Create(ctx context.Context, keyword model.ScraperKeyword) (model.ScraperKeyword, error) {
	if _, err := r.collection.InsertOne(ctx, keyword); err != nil {
		return model.ScraperKeyword{}, classifyKeywordWriteError(ctx, "create keyword", err)
	}
	return keyword, nil
}

// Replace filters by source and ID and preserves provenance and creation time.
func (r *KeywordRepository) Replace(ctx context.Context, source model.Source, id string, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	var keyword model.ScraperKeyword
	err := r.collection.FindOneAndUpdate(ctx, bson.M{"_id": id, "source": source}, bson.M{
		"$set": bson.M{"query": replacement.Query, "is_active": replacement.IsActive, "updated_at": time.Now().UTC()},
	}, options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&keyword)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyKeywordWriteError(ctx, "replace keyword", err)
	}
	return keyword, nil
}

// classifyKeywordWriteError maps duplicate queries and preserves the driver cause.
func classifyKeywordWriteError(ctx context.Context, operation string, err error) error {
	if mongo.IsDuplicateKeyError(err) {
		return fmt.Errorf("%s: %w", operation, errors.Join(model.ErrDuplicateKeyword, err))
	}
	return classifyMongoError(ctx, operation, err)
}
