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

// TestScheduleRepositoryAgainstMongo checks seeding once and compare-and-set updates.
func TestScheduleRepositoryAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("pipeline_schedule_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	repo, err := NewScheduleRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Date(2026, 11, 24, 10, 0, 0, 0, time.UTC)
	defaults := model.IngestSchedule{Enabled: true, AnchorTime: "01:00", IntervalMinutes: 360, Timezone: "Asia/Ho_Chi_Minh"}
	first, err := repo.Current(ctx, defaults, now)
	if err != nil || first.Revision != 1 || !first.Enabled || first.AnchorTime != "01:00" || !first.UpdatedAt.Equal(now) {
		t.Fatalf("seed: %v %+v", err, first)
	}
	other := defaults
	other.Enabled = false
	if again, err := repo.Current(ctx, other, now.Add(time.Hour)); err != nil || again.Revision != 1 || !again.Enabled {
		t.Fatalf("second read re-seeded: %v %+v", err, again)
	}
	next := model.IngestSchedule{Revision: 2, Enabled: false, AnchorTime: "02:30", IntervalMinutes: 180, Timezone: "Asia/Ho_Chi_Minh", UpdatedAt: now.Add(time.Hour)}
	if err := repo.Update(ctx, 1, next); err != nil {
		t.Fatal(err)
	}
	if err := repo.Update(ctx, 1, next); !errors.Is(err, model.ErrScheduleRevisionConflict) {
		t.Fatalf("stale update = %v", err)
	}
	stored, err := repo.Current(ctx, defaults, now)
	if err != nil || stored.Revision != 2 || stored.Enabled || stored.AnchorTime != "02:30" || stored.IntervalMinutes != 180 {
		t.Fatalf("after update: %v %+v", err, stored)
	}
}
