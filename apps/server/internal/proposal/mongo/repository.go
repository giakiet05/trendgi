// Package proposalmongo persists keyword proposals in the collection the Processor writes.
package proposalmongo

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/proposal/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Collection is shared with the Processor, which creates its indexes and inserts PENDING proposals.
const Collection = "keyword_proposals"

// Repository reads proposals and applies decisions with compare-and-set on the revision.
type Repository struct{ collection *mongo.Collection }

// NewRepository binds the collection without performing I/O; a nil database fails.
func NewRepository(database *mongo.Database) (*Repository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &Repository{collection: database.Collection(Collection)}, nil
}

// List returns proposals of one namespace (live by default) newest first with the matching total.
func (r *Repository) List(ctx context.Context, query model.ListOptions) (model.Page, error) {
	if err := model.ValidateListOptions(query); err != nil {
		return model.Page{}, err
	}
	// Live proposals have no namespace; legacy ones without the field count as live until backfilled.
	filter := bson.M{"namespace": nil}
	if query.Namespace != "" {
		filter["namespace"] = query.Namespace
	}
	if query.Status != "" {
		filter["status"] = query.Status
	}
	total, err := r.collection.CountDocuments(ctx, filter)
	if err != nil {
		return model.Page{}, classify(ctx, "count keyword proposals", err)
	}
	sort := bson.D{{Key: "created_at", Value: -1}, {Key: "_id", Value: 1}}
	if query.ByScore {
		sort = append(bson.D{{Key: "review.score", Value: -1}}, sort...)
	}
	cursor, err := r.collection.Find(ctx, filter, options.Find().
		SetSort(sort).
		SetSkip((query.PageNumber-1)*query.PageSize).SetLimit(query.PageSize))
	if err != nil {
		return model.Page{}, classify(ctx, "list keyword proposals", err)
	}
	items := []model.KeywordProposal{}
	if err := cursor.All(ctx, &items); err != nil {
		return model.Page{}, classify(ctx, "decode keyword proposals", err)
	}
	return model.Page{Items: items, TotalItems: total}, nil
}

// FindByID returns one proposal or ErrProposalNotFound.
func (r *Repository) FindByID(ctx context.Context, id string) (model.KeywordProposal, error) {
	var proposal model.KeywordProposal
	err := r.collection.FindOne(ctx, bson.M{"_id": id}).Decode(&proposal)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return proposal, model.ErrProposalNotFound
	}
	if err != nil {
		return proposal, classify(ctx, "find keyword proposal", err)
	}
	return proposal, nil
}

// Decide applies a decision only while the proposal is PENDING at the expected revision.
//
// Returns the updated proposal with the next revision, ErrProposalNotFound for a
// missing proposal, or ErrDecisionConflict with the current proposal when another
// decision or writer changed it first.
func (r *Repository) Decide(ctx context.Context, id string, expected int64, decision model.Decision) (model.KeywordProposal, error) {
	set := bson.M{"status": decision.Status, "decided_at": decision.DecidedAt}
	if decision.DecidedBy != "" {
		set["decided_by"] = decision.DecidedBy
	}
	if len(decision.Keywords) > 0 {
		set["keywords"] = decision.Keywords
	}
	if decision.ExpiredReason != "" {
		set["expired_reason"] = decision.ExpiredReason
	}
	var proposal model.KeywordProposal
	err := r.collection.FindOneAndUpdate(ctx,
		bson.M{"_id": id, "status": model.StatusPending, "revision": expected},
		bson.M{"$set": set, "$inc": bson.M{"revision": 1}},
		options.FindOneAndUpdate().SetReturnDocument(options.After)).Decode(&proposal)
	if err == nil {
		return proposal, nil
	}
	if !errors.Is(err, mongo.ErrNoDocuments) {
		return proposal, classify(ctx, "decide keyword proposal", err)
	}
	current, findErr := r.FindByID(ctx, id)
	if findErr != nil {
		return current, findErr
	}
	return current, model.ErrDecisionConflict
}

// Restore moves an EXPIRED (archived) proposal back to PENDING at the expected revision, resetting its TTL from now.
func (r *Repository) Restore(ctx context.Context, id string, expected int64, now time.Time) (model.KeywordProposal, error) {
	var proposal model.KeywordProposal
	err := r.collection.FindOneAndUpdate(ctx,
		bson.M{"_id": id, "status": model.StatusExpired, "revision": expected},
		bson.M{
			"$set":   bson.M{"status": model.StatusPending, "restored_at": now},
			"$unset": bson.M{"decided_at": "", "decided_by": "", "expired_reason": ""},
			"$inc":   bson.M{"revision": 1},
		},
		options.FindOneAndUpdate().SetReturnDocument(options.After),
	).Decode(&proposal)
	if err == nil {
		return proposal, nil
	}
	if !errors.Is(err, mongo.ErrNoDocuments) {
		return proposal, classify(ctx, "restore keyword proposal", err)
	}
	current, findErr := r.FindByID(ctx, id)
	if findErr != nil {
		return current, findErr
	}
	return current, model.ErrDecisionConflict
}

// Delete removes one proposal; a missing proposal returns ErrProposalNotFound.
func (r *Repository) Delete(ctx context.Context, id string) error {
	result, err := r.collection.DeleteOne(ctx, bson.M{"_id": id})
	if err != nil {
		return classify(ctx, "delete keyword proposal", err)
	}
	if result.DeletedCount == 0 {
		return model.ErrProposalNotFound
	}
	return nil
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
