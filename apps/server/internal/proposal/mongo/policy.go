package proposalmongo

import (
	"context"
	"errors"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// PolicyCollection holds the single keyword expiry and review policy document.
const PolicyCollection = "keyword_policy"

// PolicyStore reads and replaces the keyword policy with compare-and-set on its revision.
type PolicyStore struct{ collection *mongo.Collection }

// NewPolicyStore binds the collection without performing I/O; a nil database fails.
func NewPolicyStore(database *mongo.Database) (*PolicyStore, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &PolicyStore{collection: database.Collection(PolicyCollection)}, nil
}

// Current returns the stored policy, seeding the defaults on first read.
//
// Fields missing from an older stored document keep their default values.
func (s *PolicyStore) Current(ctx context.Context, now time.Time) (model.Policy, error) {
	defaults := model.DefaultPolicy()
	defaults.UpdatedAt = now.UTC().Truncate(time.Millisecond)
	_, err := s.collection.UpdateOne(ctx, bson.M{"_id": model.PolicyID}, bson.M{"$setOnInsert": defaults}, options.UpdateOne().SetUpsert(true))
	if err != nil && !mongo.IsDuplicateKeyError(err) {
		return model.Policy{}, classify(ctx, "seed keyword policy", err)
	}
	policy := model.DefaultPolicy()
	if err := s.collection.FindOne(ctx, bson.M{"_id": model.PolicyID}).Decode(&policy); err != nil {
		return model.Policy{}, classify(ctx, "read keyword policy", err)
	}
	return policy, nil
}

// Replace stores a validated policy when the stored revision equals expected, and returns it with the next revision.
//
// Returns ErrPolicyConflict when another update came first.
func (s *PolicyStore) Replace(ctx context.Context, expected int64, policy model.Policy, now time.Time) (model.Policy, error) {
	policy.ID = model.PolicyID
	policy.Revision = expected + 1
	policy.UpdatedAt = now.UTC().Truncate(time.Millisecond)
	result, err := s.collection.ReplaceOne(ctx, bson.M{"_id": model.PolicyID, "revision": expected}, policy)
	if err != nil {
		return model.Policy{}, classify(ctx, "replace keyword policy", err)
	}
	if result.MatchedCount == 0 {
		return model.Policy{}, model.ErrPolicyConflict
	}
	return policy, nil
}
