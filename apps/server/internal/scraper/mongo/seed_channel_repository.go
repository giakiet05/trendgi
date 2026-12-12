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
	return &SeedChannelRepository{collection: database.Collection(seedChannelsCollection)}, nil
}

// List returns matching seeds with stable sorting and an unpaginated total.
// Count and page are separate reads, so concurrent writes can change the total.
func (r *SeedChannelRepository) List(ctx context.Context, source model.Source, query model.SeedChannelListOptions) (model.SeedChannelPage, error) {
	if err := model.ValidateSeedChannelListOptions(query); err != nil {
		return model.SeedChannelPage{}, err
	}
	filter := bson.M{"source": source}
	if query.IsActive != nil {
		filter["is_active"] = *query.IsActive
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
	return model.SeedChannelPage{Items: items, TotalItems: total}, nil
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
