package scrapermongo

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestControlRepositoryCASAndSlot exercises real competing actions and paused uniqueness.
func TestControlRepositoryCASAndSlot(t *testing.T) {
	repo := newRunIntegrationRepository(t)
	ctx := context.Background()
	run := runFixture(1)
	run.Status = model.RunRunning
	run, _, err := repo.Create(ctx, run)
	if err != nil {
		t.Fatal(err)
	}
	var group sync.WaitGroup
	outcomes := make(chan error, 2)
	for _, action := range []string{"pause", "cancel"} {
		group.Go(func() { _, err := repo.RequestControl(ctx, run.ID, 0, action, time.Now().UTC()); outcomes <- err })
	}
	group.Wait()
	close(outcomes)
	wins, conflicts := 0, 0
	for err := range outcomes {
		if err == nil {
			wins++
		} else if errors.Is(err, model.ErrControlConflict) {
			conflicts++
		} else {
			t.Fatal(err)
		}
	}
	if wins != 1 || conflicts != 1 {
		t.Fatalf("CAS: wins=%d conflicts=%d", wins, conflicts)
	}
	saved, err := repo.FindByID(ctx, run.ID)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := repo.RequestControl(ctx, run.ID, 0, saved.ControlAction, time.Now().UTC()); err != nil {
		t.Fatal(err)
	}
	for _, state := range model.ActiveRunStatuses() {
		saved.Status = state
		saved, err = repo.SaveProgress(ctx, saved)
		if err != nil {
			t.Fatal(err)
		}
		if _, _, err := repo.Create(ctx, runFixture(2)); !errors.Is(err, model.ErrScraperRunAlreadyActive) {
			t.Fatalf("slot released in %s: %v", state, err)
		}
	}
}

// TestControlIndexMigration refuses active work and retains historical records.
func TestControlIndexMigration(t *testing.T) {
	repo := newRunIntegrationRepository(t)
	ctx := context.Background()
	indexes := repo.collection.Indexes()
	if err := indexes.DropOne(ctx, "uq_active_run_source"); err != nil {
		t.Fatal(err)
	}
	_, err := indexes.CreateOne(ctx, mongo.IndexModel{Keys: bson.D{{Key: "source", Value: 1}}, Options: options.Index().SetName("uq_active_run_source").SetUnique(true).SetPartialFilterExpression(bson.M{"status": bson.M{"$in": bson.A{model.RunQueued, model.RunRunning}}})})
	if err != nil {
		t.Fatal(err)
	}
	run, _, err := repo.Create(ctx, runFixture(1))
	if err != nil {
		t.Fatal(err)
	}
	if err := MigrateRunControlIndex(ctx, repo.collection.Database()); err == nil {
		t.Fatal("migration accepted active run")
	}
	run.Status = model.RunCompleted
	if _, err := repo.SaveProgress(ctx, run); err != nil {
		t.Fatal(err)
	}
	for range 2 {
		if err := MigrateRunControlIndex(ctx, repo.collection.Database()); err != nil {
			t.Fatal(err)
		}
	}
	history, err := repo.FindByID(ctx, run.ID)
	if err != nil || history.Status != model.RunCompleted {
		t.Fatal("history lost", err)
	}
	paused := runFixture(2)
	paused.Status = model.RunPaused
	if _, _, err := repo.Create(ctx, paused); err != nil {
		t.Fatal(err)
	}
	if _, _, err := repo.Create(ctx, runFixture(3)); !errors.Is(err, model.ErrScraperRunAlreadyActive) {
		t.Fatal(err)
	}
}
