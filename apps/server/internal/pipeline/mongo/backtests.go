package pipelinemongo

import (
	"context"
	"errors"
	"fmt"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// BacktestCollection stores backtest series (ADR-0020).
const BacktestCollection = "backtest_series"

// backtestListLimit bounds the series history.
const backtestListLimit = 50

// BacktestRepository persists backtest series with optimistic concurrency on `revision`.
type BacktestRepository struct{ collection *mongo.Collection }

// NewBacktestRepository binds the repository to a database without I/O.
//
// Parameters:
//   - database: the server database.
//
// Returns the repository or an error when database is nil.
func NewBacktestRepository(database *mongo.Database) (*BacktestRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &BacktestRepository{collection: database.Collection(BacktestCollection)}, nil
}

// EnsureBacktestIndexes makes series names unique (a name is a topic namespace) and indexes open series.
func EnsureBacktestIndexes(ctx context.Context, database *mongo.Database) error {
	_, err := database.Collection(BacktestCollection).Indexes().CreateMany(ctx, []mongo.IndexModel{
		{Keys: bson.D{{Key: "name", Value: 1}}, Options: options.Index().SetName("uq_backtest_name").SetUnique(true)},
		{Keys: bson.D{{Key: "status", Value: 1}, {Key: "created_at", Value: 1}}, Options: options.Index().SetName("backtest_status_created")},
	})
	if err != nil {
		return fmt.Errorf("create backtest indexes: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// Create stores a new series; ErrBacktestNameTaken when the name is already used.
func (r *BacktestRepository) Create(ctx context.Context, series model.BacktestSeries) error {
	if _, err := r.collection.InsertOne(ctx, series); err != nil {
		if mongo.IsDuplicateKeyError(err) {
			return model.ErrBacktestNameTaken
		}
		return fmt.Errorf("insert backtest series: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return nil
}

// FindByID returns one series; ErrBacktestNotFound when it does not exist.
func (r *BacktestRepository) FindByID(ctx context.Context, id string) (model.BacktestSeries, error) {
	var series model.BacktestSeries
	err := r.collection.FindOne(ctx, bson.M{"_id": id}).Decode(&series)
	if errors.Is(err, mongo.ErrNoDocuments) {
		return series, model.ErrBacktestNotFound
	}
	if err != nil {
		return series, fmt.Errorf("find backtest series: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return series, nil
}

// List returns the most recent series, newest first.
func (r *BacktestRepository) List(ctx context.Context) ([]model.BacktestSeries, error) {
	return r.list(ctx, bson.M{}, bson.D{{Key: "created_at", Value: -1}}, backtestListLimit)
}

// ListOpen returns running and paused series, oldest first, for the tracker.
func (r *BacktestRepository) ListOpen(ctx context.Context) ([]model.BacktestSeries, error) {
	return r.list(ctx, bson.M{"status": bson.M{"$in": bson.A{model.BacktestRunning, model.BacktestPaused}}},
		bson.D{{Key: "created_at", Value: 1}}, 0)
}

// list runs a sorted, optionally limited find.
func (r *BacktestRepository) list(ctx context.Context, filter bson.M, sort bson.D, limit int64) ([]model.BacktestSeries, error) {
	opts := options.Find().SetSort(sort)
	if limit > 0 {
		opts.SetLimit(limit)
	}
	cursor, err := r.collection.Find(ctx, filter, opts)
	if err != nil {
		return nil, fmt.Errorf("list backtest series: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	series := []model.BacktestSeries{}
	if err := cursor.All(ctx, &series); err != nil {
		return nil, fmt.Errorf("decode backtest series: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	return series, nil
}

// Save replaces a series if its revision is unchanged and returns it with the next revision;
// ErrBacktestControlConflict when another writer saved it first.
func (r *BacktestRepository) Save(ctx context.Context, series model.BacktestSeries) (model.BacktestSeries, error) {
	expected := series.Revision
	series.Revision++
	result, err := r.collection.ReplaceOne(ctx, bson.M{"_id": series.ID, "revision": expected}, series)
	if err != nil {
		return series, fmt.Errorf("save backtest series: %w", errors.Join(model.ErrDatabaseUnavailable, err))
	}
	if result.MatchedCount == 0 {
		return series, model.ErrBacktestControlConflict
	}
	return series, nil
}
