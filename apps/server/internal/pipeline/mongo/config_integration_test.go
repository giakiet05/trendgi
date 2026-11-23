package pipelinemongo

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestConfigRepositoryAgainstMongo checks seeding once, compare-and-set updates and history order.
func TestConfigRepositoryAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("pipeline_config_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	if err := EnsureConfigIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	repo, err := NewConfigRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 11, 23, 10, 0, 0, 0, time.UTC)
	defaults := model.ProcessingParameters{MinClusterSize: 100, Detection: &model.DetectionParameters{ZThreshold: 6}}
	first, err := repo.Current(ctx, defaults, now)
	if err != nil || first.Revision != 1 || first.Parameters.MinClusterSize != 100 || first.Parameters.Detection.ZThreshold != 6 {
		t.Fatalf("seed: %v %+v", err, first)
	}
	if again, err := repo.Current(ctx, model.ProcessingParameters{MinClusterSize: 5}, now.Add(time.Hour)); err != nil || again.Parameters.MinClusterSize != 100 || !again.UpdatedAt.Equal(now) {
		t.Fatalf("a later read must not reseed: %v %+v", err, again)
	}
	next := model.ProcessingConfig{Revision: 2, Parameters: model.ProcessingParameters{MinClusterSize: 120, Detection: &model.DetectionParameters{ZThreshold: 7}}, UpdatedAt: now, Note: "tune"}
	entry := model.ConfigRevision{ID: "r2", Revision: 2, Changes: []model.ConfigChange{{Key: "min_cluster_size", Before: 100.0, After: 120.0}}, Note: "tune", At: now}
	if err := repo.Update(ctx, 1, next, entry); err != nil {
		t.Fatal(err)
	}
	if err := repo.Update(ctx, 1, next, entry); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("stale update: %v", err)
	}
	current, err := repo.Current(ctx, defaults, now)
	if err != nil || current.Revision != 2 || current.Parameters.MinClusterSize != 120 || current.Note != "tune" {
		t.Fatalf("after update: %v %+v", err, current)
	}
	history, err := repo.History(ctx, 10)
	if err != nil || len(history) != 1 || history[0].Changes[0].Key != "min_cluster_size" {
		t.Fatalf("history: %v %+v", err, history)
	}
}
