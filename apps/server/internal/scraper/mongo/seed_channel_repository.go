package scrapermongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const seedChannelsCollection = "scraper_seed_channels"

// FindActive returns all active source targets in stable ID order, without paging.
func (r *SeedChannelRepository) FindActive(ctx context.Context, source model.Source) ([]model.SeedChannel, error) {
	cursor, err := r.collection.Find(ctx, bson.M{"source": source, "is_active": true}, options.Find().SetSort(bson.D{{Key: "_id", Value: 1}}))
	if err != nil {
		return nil, classifyMongoError(ctx, "find active seeds", err)
	}
	items := make([]model.SeedChannel, 0)
	if err := cursor.All(ctx, &items); err != nil {
		return nil, classifyMongoError(ctx, "decode active seeds", err)
	}
	return items, nil
}

// SeedChannelRepository implements source-scoped seed persistence in MongoDB.
type SeedChannelRepository struct {
	collection *mongo.Collection
	states     *mongo.Collection
}

var _ service.SeedChannelRepository = (*SeedChannelRepository)(nil)

// Delete permanently removes one seed of source; a seed of another source or a missing one returns
// ErrSeedChannelNotFound.
func (r *SeedChannelRepository) Delete(ctx context.Context, source model.Source, id string) error {
	result, err := r.collection.DeleteOne(ctx, bson.M{"_id": id, "source": source})
	if err != nil {
		return classifyMongoError(ctx, "delete seed channel", err)
	}
	if result.DeletedCount == 0 {
		return model.ErrSeedChannelNotFound
	}
	return nil
}

// NewSeedChannelRepository binds the seed collection without performing I/O.
func NewSeedChannelRepository(database *mongo.Database) (*SeedChannelRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &SeedChannelRepository{collection: database.Collection(seedChannelsCollection), states: database.Collection(crawlStatesCollection)}, nil
}

// List returns matching seeds with stable sorting, their crawl states and an unpaginated total.
// Count and page are separate reads, so concurrent writes can change the total.
func (r *SeedChannelRepository) List(ctx context.Context, source model.Source, query model.SeedChannelListOptions) (model.SeedChannelPage, error) {
	if err := model.ValidateSeedChannelListOptions(query); err != nil {
		return model.SeedChannelPage{}, err
	}
	filter := bson.M{"source": source}
	if query.IsActive != nil {
		filter["is_active"] = *query.IsActive
	}
	if query.Crawl != "" {
		var keys []string
		if err := r.states.Distinct(ctx, "key", crawlFilter(source, query.Crawl)).Decode(&keys); err != nil {
			return model.SeedChannelPage{}, classifyMongoError(ctx, "filter seeds by crawl state", err)
		}
		filter["target_key"] = bson.M{"$in": keys}
	}
	total, err := r.collection.CountDocuments(ctx, filter)
	if err != nil {
		return model.SeedChannelPage{}, classifyMongoError(ctx, "count seed channels", err)
	}
	direction := 1
	if query.Descending {
		direction = -1
	}
	cursor, err := r.collection.Find(ctx, filter, options.Find().
		SetSort(bson.D{{Key: string(query.Sort), Value: direction}, {Key: "_id", Value: 1}}).
		SetSkip((query.PageNumber-1)*query.PageSize).
		SetLimit(query.PageSize))
	if err != nil {
		return model.SeedChannelPage{}, classifyMongoError(ctx, "list seed channels", err)
	}
	items := make([]model.SeedChannel, 0)
	// All closes the cursor, including on decoding failure.
	if err := cursor.All(ctx, &items); err != nil {
		return model.SeedChannelPage{}, classifyMongoError(ctx, "decode seed channel page", err)
	}
	if err := r.attachCrawls(ctx, source, items); err != nil {
		return model.SeedChannelPage{}, err
	}
	return model.SeedChannelPage{Items: items, TotalItems: total}, nil
}

// crawlFilter returns the crawl-state query behind one seed filter.
func crawlFilter(source model.Source, crawl model.SeedCrawlFilter) bson.M {
	filter := bson.M{"source": source, "kind": model.TargetKindSeed}
	switch crawl {
	case model.SeedCrawlFailing:
		filter["consecutive_failures"] = bson.M{"$gt": 0}
	case model.SeedCrawlSilent:
		filter["last_success_at"], filter["latest_published_at"] = bson.M{"$type": "date"}, nil
	case model.SeedCrawlDormant:
		filter["dormant"] = true
	}
	return filter
}

// attachCrawls sets the stored crawl state of every seed that has one.
func (r *SeedChannelRepository) attachCrawls(ctx context.Context, source model.Source, seeds []model.SeedChannel) error {
	if len(seeds) == 0 {
		return nil
	}
	ids := make([]string, 0, len(seeds))
	for _, seed := range seeds {
		ids = append(ids, model.CrawlStateID(source, model.TargetKindSeed, seed.TargetKey))
	}
	cursor, err := r.states.Find(ctx, bson.M{"_id": bson.M{"$in": ids}})
	if err != nil {
		return classifyMongoError(ctx, "find seed crawl states", err)
	}
	var states []model.CrawlState
	if err := cursor.All(ctx, &states); err != nil {
		return classifyMongoError(ctx, "decode seed crawl states", err)
	}
	byKey := make(map[string]*model.CrawlState, len(states))
	for index := range states {
		byKey[states[index].Key] = &states[index]
	}
	for index := range seeds {
		seeds[index].Crawl = byKey[seeds[index].TargetKey]
	}
	return nil
}

// Create inserts one seed; uniqueness is enforced by the source/target index.
func (r *SeedChannelRepository) Create(ctx context.Context, seed model.SeedChannel) (model.SeedChannel, error) {
	if _, err := r.collection.InsertOne(ctx, seed); err != nil {
		return model.SeedChannel{}, classifySeedWriteError(ctx, "create seed channel", err)
	}
	return seed, nil
}

// Replace updates mutable fields only when both the ID and owning source match.
func (r *SeedChannelRepository) Replace(ctx context.Context, source model.Source, id string, replacement model.SeedChannelReplacement) (model.SeedChannel, error) {
	var seed model.SeedChannel
	err := r.collection.FindOneAndUpdate(ctx, bson.M{"_id": id, "source": source}, bson.M{
		"$set": bson.M{
			"target_key": replacement.TargetKey, "display_name": replacement.DisplayName,
			"url": replacement.URL, "is_active": replacement.IsActive, "channel_config": replacement.ChannelConfig,
			"updated_at": time.Now().UTC(),
		},
	}, options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&seed)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return model.SeedChannel{}, model.ErrSeedChannelNotFound
	}
	if err != nil {
		return model.SeedChannel{}, classifySeedWriteError(ctx, "replace seed channel", err)
	}
	return seed, nil
}
