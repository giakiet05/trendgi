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
	policy     *mongo.Collection
}

var _ service.KeywordRepository = (*KeywordRepository)(nil)

// NewKeywordRepository binds the collection without I/O; nil databases fail.
func NewKeywordRepository(database *mongo.Database) (*KeywordRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &KeywordRepository{
		collection: database.Collection(keywordsCollection),
		policy:     database.Collection("keyword_policy"),
	}, nil
}

// UserKeywordDefaultTTLHours reads the optional default TTL for USER keywords from `keyword_policy`.
// Missing documents or fields return nil (no default expiry).
func (r *KeywordRepository) UserKeywordDefaultTTLHours(ctx context.Context) (*int, error) {
	var doc struct {
		Hours *int `bson:"user_keyword_default_ttl_hours"`
	}
	err := r.policy.FindOne(ctx, bson.M{"_id": "current"}).Decode(&doc)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return nil, nil
	}
	if err != nil {
		return nil, classifyMongoError(ctx, "read default user keyword TTL", err)
	}
	return doc.Hours, nil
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
	if query.TopicID != nil {
		filter["origin.topic_id"] = *query.TopicID
	}
	if query.Archived != nil {
		if *query.Archived {
			filter["archived_at"] = bson.M{"$ne": nil}
		} else {
			filter["archived_at"] = nil
		}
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
//
// Turning a keyword on restarts its lifecycle (ActivatedAt, cleared stop fields, zero empty crawls);
// turning it off records a MANUAL stop. A nil expiry removes any explicit end of life.
func (r *KeywordRepository) Replace(ctx context.Context, source model.Source, id string, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	var current model.ScraperKeyword
	err := r.collection.FindOne(ctx, bson.M{"_id": id, "source": source}).Decode(&current)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyMongoError(ctx, "load keyword", err)
	}
	now := time.Now().UTC().Truncate(time.Millisecond)
	set := bson.M{"query": replacement.Query, "is_active": replacement.IsActive, "updated_at": now}
	unset := bson.M{}
	if replacement.ExpiresAt != nil {
		set["expires_at"] = *replacement.ExpiresAt
	} else {
		unset["expires_at"] = ""
	}
	switch {
	case replacement.IsActive && !current.IsActive:
		set["activated_at"] = now
		for _, field := range []string{"archived_at", "disabled_at", "disabled_reason", "flagged_reason", "empty_crawls"} {
			unset[field] = ""
		}
	case !replacement.IsActive && current.IsActive:
		set["disabled_at"] = now
		set["disabled_reason"] = model.KeywordStopManual
	}
	update := bson.M{"$set": set}
	if len(unset) > 0 {
		update["$unset"] = unset
	}
	var keyword model.ScraperKeyword
	err = r.collection.FindOneAndUpdate(ctx, bson.M{"_id": id, "source": source}, update,
		options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&keyword)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyKeywordWriteError(ctx, "replace keyword", err)
	}
	return keyword, nil
}

// FindAll returns every keyword of every source in stable ID order, for the expiry sweep.
func (r *KeywordRepository) FindAll(ctx context.Context) ([]model.ScraperKeyword, error) {
	cursor, err := r.collection.Find(ctx, bson.M{}, options.Find().SetSort(bson.D{{Key: "_id", Value: 1}}))
	if err != nil {
		return nil, classifyMongoError(ctx, "find keywords", err)
	}
	items := make([]model.ScraperKeyword, 0)
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classifyMongoError(ctx, "decode keywords", err)
	}
	return items, nil
}

// SaveLifecycle writes the activation and lifecycle fields the expiry sweep computed for one keyword.
//
// Query, provenance and creation time are never touched. Returns ErrKeywordNotFound for a missing keyword.
func (r *KeywordRepository) SaveLifecycle(ctx context.Context, keyword model.ScraperKeyword) error {
	set := bson.M{"is_active": keyword.IsActive, "updated_at": keyword.UpdatedAt, "empty_crawls": keyword.EmptyCrawls,
		"items_into_topic": keyword.ItemsIntoTopic}
	unset := bson.M{}
	optionalTime := func(name string, value *time.Time) {
		if value != nil {
			set[name] = *value
		} else {
			unset[name] = ""
		}
	}
	optionalReason := func(name string, value model.KeywordStopReason) {
		if value != "" {
			set[name] = value
		} else {
			unset[name] = ""
		}
	}
	optionalTime("activated_at", keyword.ActivatedAt)
	optionalTime("archived_at", keyword.ArchivedAt)
	optionalTime("disabled_at", keyword.DisabledAt)
	optionalTime("last_hit_at", keyword.LastHitAt)
	optionalTime("evaluated_until", keyword.EvaluatedUntil)
	optionalReason("disabled_reason", keyword.DisabledReason)
	optionalReason("flagged_reason", keyword.FlaggedReason)
	update := bson.M{"$set": set}
	if len(unset) > 0 {
		update["$unset"] = unset
	}
	result, err := r.collection.UpdateOne(ctx, bson.M{"_id": keyword.ID}, update)
	if err != nil {
		return classifyMongoError(ctx, "save keyword lifecycle", err)
	}
	if result.MatchedCount == 0 {
		return model.ErrKeywordNotFound
	}
	return nil
}

// Delete removes one keyword; a missing keyword returns ErrKeywordNotFound.
func (r *KeywordRepository) Delete(ctx context.Context, id string) error {
	result, err := r.collection.DeleteOne(ctx, bson.M{"_id": id})
	if err != nil {
		return classifyMongoError(ctx, "delete keyword", err)
	}
	if result.DeletedCount == 0 {
		return model.ErrKeywordNotFound
	}
	return nil
}

// DeleteFromSource permanently removes one keyword of source; a keyword of another source or a missing one
// returns ErrKeywordNotFound.
func (r *KeywordRepository) DeleteFromSource(ctx context.Context, source model.Source, id string) error {
	result, err := r.collection.DeleteOne(ctx, bson.M{"_id": id, "source": source})
	if err != nil {
		return classifyMongoError(ctx, "delete keyword", err)
	}
	if result.DeletedCount == 0 {
		return model.ErrKeywordNotFound
	}
	return nil
}

// Archive moves a keyword into the archive, stopping collection until restored or deleted.
// Returns ErrKeywordNotFound when the keyword does not belong to source.
func (r *KeywordRepository) Archive(ctx context.Context, source model.Source, id string, now time.Time) (model.ScraperKeyword, error) {
	ts := now.UTC().Truncate(time.Millisecond)
	var keyword model.ScraperKeyword
	err := r.collection.FindOneAndUpdate(ctx,
		bson.M{"_id": id, "source": source},
		bson.M{
			"$set":   bson.M{"is_active": false, "archived_at": ts, "disabled_at": ts, "disabled_reason": model.KeywordStopArchived, "updated_at": ts},
			"$unset": bson.M{"flagged_reason": ""},
		},
		options.FindOneAndUpdate().SetReturnDocument(options.After),
	).Decode(&keyword)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyMongoError(ctx, "archive keyword", err)
	}
	return keyword, nil
}

// Restore activates an archived or stopped keyword, resetting its TTL from now.
// For USER keywords whose explicit expiry is already in the past, defaultUserTTL sets a fresh expiry (or clears it when nil).
func (r *KeywordRepository) Restore(ctx context.Context, source model.Source, id string, now time.Time, defaultUserTTL *time.Duration) (model.ScraperKeyword, error) {
	var current model.ScraperKeyword
	err := r.collection.FindOne(ctx, bson.M{"_id": id, "source": source}).Decode(&current)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyMongoError(ctx, "load keyword for restore", err)
	}
	ts := now.UTC().Truncate(time.Millisecond)
	set := bson.M{"is_active": true, "activated_at": ts, "updated_at": ts}
	unset := bson.M{"archived_at": "", "disabled_at": "", "disabled_reason": "", "flagged_reason": "", "empty_crawls": ""}
	if current.Origin.Type == model.KeywordOriginUser && current.ExpiresAt != nil && !current.ExpiresAt.After(ts) {
		if defaultUserTTL != nil && *defaultUserTTL > 0 {
			set["expires_at"] = ts.Add(*defaultUserTTL)
		} else {
			unset["expires_at"] = ""
		}
	}
	var keyword model.ScraperKeyword
	err = r.collection.FindOneAndUpdate(ctx,
		bson.M{"_id": id, "source": source},
		bson.M{"$set": set, "$unset": unset},
		options.FindOneAndUpdate().SetReturnDocument(options.After),
	).Decode(&keyword)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.ScraperKeyword{}, model.ErrKeywordNotFound
	}
	if err != nil {
		return model.ScraperKeyword{}, classifyMongoError(ctx, "restore keyword", err)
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
