package archive

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// archiveDatabase connects to a fresh database, or skips without MONGODB_TEST_URI.
func archiveDatabase(t *testing.T) *mongo.Database {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("archive_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	return database
}

func TestRepositoryLockAndSlot(t *testing.T) {
	database := archiveDatabase(t)
	ctx := context.Background()
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	repository, _ := NewRepository(database)
	now := time.Now().UTC().Truncate(time.Millisecond)
	slot := now.Add(-time.Hour)
	first := Run{ID: "r1", Trigger: TriggerSchedule, ScheduledFor: &slot, Status: StatusQueued, Lock: lockValue, CreatedAt: now}
	if err := repository.CreateRun(ctx, first); err != nil {
		t.Fatal(err)
	}
	if err := repository.CreateRun(ctx, Run{ID: "r2", Trigger: TriggerManual, Status: StatusQueued, Lock: lockValue, CreatedAt: now}); !errors.Is(err, ErrRunActive) {
		t.Fatalf("second active run: err = %v", err)
	}
	first.Status = StatusSucceeded
	if err := repository.SaveRun(ctx, first); err != nil {
		t.Fatal(err)
	}
	if err := repository.CreateRun(ctx, Run{ID: "r3", Trigger: TriggerSchedule, ScheduledFor: &slot, Status: StatusQueued, Lock: lockValue, CreatedAt: now}); !errors.Is(err, ErrSlotTaken) {
		t.Fatalf("same slot: err = %v", err)
	}
	if err := repository.CreateRun(ctx, Run{ID: "r4", Trigger: TriggerManual, Status: StatusQueued, Lock: lockValue, CreatedAt: now.Add(time.Second)}); err != nil {
		t.Fatalf("run after the lock was released: %v", err)
	}
	active, err := repository.ListActive(ctx)
	if err != nil || len(active) != 1 || active[0].ID != "r4" {
		t.Fatalf("active = %+v, err = %v", active, err)
	}
	cancelled, err := repository.RequestCancel(ctx, "r4", now)
	if err != nil || !cancelled.CancelRequested {
		t.Fatalf("cancel = %+v, err = %v", cancelled, err)
	}
	settings, err := repository.CurrentSettings(ctx, DefaultSettings(), now)
	if err != nil || settings.Revision != 1 || !settings.Paused {
		t.Fatalf("settings = %+v, err = %v", settings, err)
	}
	if err := repository.UpdateSettings(ctx, 2, settings); !errors.Is(err, ErrRevisionConflict) {
		t.Fatalf("stale update: err = %v", err)
	}
}
