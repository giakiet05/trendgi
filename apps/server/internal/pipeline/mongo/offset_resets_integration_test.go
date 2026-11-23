package pipelinemongo

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestOffsetResetRepository verifies storing, the newest reset and the history order against MongoDB.
func TestOffsetResetRepository(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("offset_resets_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = database.Drop(ctx)
		_ = client.Disconnect(ctx)
	})
	ctx := context.Background()
	if err := EnsureOffsetResetIndexes(ctx, database); err != nil {
		t.Fatalf("indexes: %v", err)
	}
	repository, err := NewOffsetResetRepository(database)
	if err != nil {
		t.Fatalf("repository: %v", err)
	}
	if latest, err := repository.Latest(ctx); err != nil || latest != nil {
		t.Fatalf("expected no reset yet, got %+v %v", latest, err)
	}
	base := time.Date(2026, 11, 20, 0, 0, 0, 0, time.UTC)
	for i, id := range []string{"older", "newer"} {
		reset := model.OffsetReset{ID: id, RequestedAt: base.Add(time.Duration(i) * time.Hour), Target: model.ResetTargetLatest,
			Partitions: []model.ResetPartition{{Topic: "raw-news", Partition: 0, Before: 1, After: 9}}}
		if err := repository.Create(ctx, reset); err != nil {
			t.Fatalf("create %s: %v", id, err)
		}
	}
	latest, err := repository.Latest(ctx)
	if err != nil || latest.ID != "newer" || latest.Partitions[0].After != 9 {
		t.Fatalf("expected the newer reset, got %+v %v", latest, err)
	}
	history, err := repository.List(ctx, 20)
	if err != nil || len(history) != 2 || history[0].ID != "newer" {
		t.Fatalf("expected newest first, got %+v %v", history, err)
	}
}
