package pipelinemongo

import (
	"context"
	"errors"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
)

// SourceHealthRepository reads crawl outcomes from the scraper module's run history.
type SourceHealthRepository struct{ runs *mongo.Collection }

// NewSourceHealthRepository binds the repository to a database without I/O.
func NewSourceHealthRepository(database *mongo.Database) (*SourceHealthRepository, error) {
	if database == nil {
		return nil, errors.New("MongoDB database is required")
	}
	return &SourceHealthRepository{runs: database.Collection("scraper_runs")}, nil
}

// LastSuccess returns when the newest COMPLETED crawl of each source finished; a source that never completed one is absent.
func (r *SourceHealthRepository) LastSuccess(ctx context.Context) (map[string]time.Time, error) {
	cursor, err := r.runs.Aggregate(ctx, mongo.Pipeline{
		{{Key: "$match", Value: bson.M{"status": "COMPLETED", "finished_at": bson.M{"$type": "date"}}}},
		{{Key: "$group", Value: bson.M{"_id": "$source", "at": bson.M{"$max": "$finished_at"}}}},
	})
	if err != nil {
		return nil, classify(ctx, "read last successful crawls", err)
	}
	var rows []struct {
		Source string    `bson:"_id"`
		At     time.Time `bson:"at"`
	}
	if err := cursor.All(ctx, &rows); err != nil {
		return nil, classify(ctx, "decode last successful crawls", err)
	}
	times := make(map[string]time.Time, len(rows))
	for _, row := range rows {
		times[row.Source] = row.At.UTC()
	}
	return times, nil
}
