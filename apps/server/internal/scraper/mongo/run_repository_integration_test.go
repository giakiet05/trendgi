package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"go.mongodb.org/mongo-driver/v2/bson"
)

var _ service.RunRepository = (*RunRepository)(nil)

// newRunIntegrationRepository creates an isolated database with all run indexes.
func newRunIntegrationRepository(t *testing.T) *RunRepository {
	t.Helper()
	_, collection := newIntegrationRepository(t)
	for range 2 {
		if err := EnsureRunIndexes(context.Background(), collection.Database()); err != nil {
			t.Fatal(err)
		}
	}
	repo, err := NewRunRepository(collection.Database())
	if err != nil {
		t.Fatal(err)
	}
	return repo
}

// runFixture provides stable UUIDv7 identities and a frozen command for round trips.
func runFixture(index int) model.ScraperRun {
	now := time.Now().UTC().Truncate(time.Millisecond)
	return model.ScraperRun{ID: fmt.Sprintf("019a0000-0000-7000-8000-%012d", index), CommandID: fmt.Sprintf("019a0000-0000-7000-8000-%012d", index+100), Source: model.SourceThreads, Trigger: model.TriggerManual, Status: model.RunQueued, ConfigRevision: 3, RequestedAt: now, UpdatedAt: now, Revision: 1, Counts: model.RunCounts{TargetsRequested: 1}, Input: model.PollInput{Targets: []model.PollTarget{{Kind: "SEED", TargetKey: "example", DisplayName: "Example"}}}}
}

// TestRunRepositoryLifecycle covers durable replay, CAS, active guard, and filters.
func TestRunRepositoryLifecycle(t *testing.T) {
	repo := newRunIntegrationRepository(t)
	ctx := context.Background()
	first, created, err := repo.Create(ctx, runFixture(1))
	if err != nil || !created {
		t.Fatalf("create: %#v %v", first, err)
	}
	duplicate := runFixture(2)
	duplicate.CommandID = first.CommandID
	replayed, created, err := repo.Create(ctx, duplicate)
	if err != nil || created || replayed.ID != first.ID || len(replayed.Input.Targets) != 1 {
		t.Fatalf("replay: %#v %v", replayed, err)
	}
	if _, _, err := repo.Create(ctx, runFixture(3)); !errors.Is(err, model.ErrScraperRunAlreadyActive) {
		t.Fatal(err)
	}
	stale := first
	first.Status = model.RunCompleted
	now := time.Now().UTC()
	first.FinishedAt = &now
	completed, err := repo.SaveProgress(ctx, first)
	if err != nil || completed.Revision != 2 {
		t.Fatal(err)
	}
	stale.Status = model.RunRunning
	current, err := repo.SaveProgress(ctx, stale)
	if err != nil || current.Status != model.RunCompleted || current.Revision != 2 {
		t.Fatalf("stale write regressed status: %#v %v", current, err)
	}
	second, _, err := repo.Create(ctx, runFixture(3))
	if err != nil {
		t.Fatal(err)
	}
	active, err := repo.ListActive(ctx)
	if err != nil || len(active) != 1 || active[0].ID != second.ID {
		t.Fatalf("active: %#v %v", active, err)
	}
	source, trigger := model.SourceThreads, model.TriggerManual
	page, err := repo.List(ctx, model.RunListOptions{Source: &source, Trigger: &trigger, Statuses: []model.RunStatus{model.RunCompleted}, PageNumber: 1, PageSize: 1, Sort: "requested_at", Descending: true})
	if err != nil || page.TotalItems != 1 || len(page.Items) != 1 || page.Items[0].ID != first.ID {
		t.Fatalf("filtered page: %#v %v", page, err)
	}
	if _, err := repo.FindByID(ctx, runFixture(9).ID); !errors.Is(err, model.ErrScraperRunNotFound) {
		t.Fatal(err)
	}
	canceled, cancel := context.WithCancel(ctx)
	cancel()
	if _, err := repo.ListActive(canceled); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

// TestRunRepositoryConcurrentCommands proves index-enforced cross-process guards.
func TestRunRepositoryConcurrentCommands(t *testing.T) {
	for _, same := range []bool{true, false} {
		t.Run(fmt.Sprintf("same_command_%t", same), func(t *testing.T) {
			repo := newRunIntegrationRepository(t)
			var wait sync.WaitGroup
			type outcome struct {
				run     model.ScraperRun
				created bool
				err     error
			}
			results := make(chan outcome, 2)
			for index := 1; index <= 2; index++ {
				wait.Add(1)
				go func() {
					defer wait.Done()
					run := runFixture(index)
					if same {
						run.CommandID = runFixture(1).CommandID
					}
					saved, created, err := repo.Create(context.Background(), run)
					results <- outcome{saved, created, err}
				}()
			}
			wait.Wait()
			close(results)
			created, replays, conflicts := 0, 0, 0
			for result := range results {
				switch {
				case result.err == nil && result.created:
					created++
				case result.err == nil:
					replays++
				case errors.Is(result.err, model.ErrScraperRunAlreadyActive):
					conflicts++
				default:
					t.Fatal(result.err)
				}
			}
			if created != 1 || (same && (replays != 1 || conflicts != 0)) || (!same && (replays != 0 || conflicts != 1)) {
				t.Fatalf("created/replays/conflicts %d/%d/%d", created, replays, conflicts)
			}
		})
	}
}

// TestRunTargetsReadAllActive ensures dispatch does not inherit public page limits.
func TestRunTargetsReadAllActive(t *testing.T) {
	_, collection := newIntegrationRepository(t)
	db := collection.Database()
	ctx := context.Background()
	for index := 1; index <= 125; index++ {
		if _, err := db.Collection(seedChannelsCollection).InsertOne(ctx, model.SeedChannel{ID: fmt.Sprint(index), Source: model.SourceThreads, IsActive: true}); err != nil {
			t.Fatal(err)
		}
		if _, err := db.Collection(keywordsCollection).InsertOne(ctx, mongoKeywordFixture(index, model.SourceThreads)); err != nil {
			t.Fatal(err)
		}
	}
	for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok} {
		if _, err := db.Collection(seedChannelsCollection).InsertOne(ctx, model.SeedChannel{ID: "inactive-" + string(source), Source: source, IsActive: source == model.SourceTikTok}); err != nil {
			t.Fatal(err)
		}
	}
	seeds, err := NewSeedChannelRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	keywords, err := NewKeywordRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	activeSeeds, err := seeds.FindActive(ctx, model.SourceThreads)
	if err != nil || len(activeSeeds) != 125 {
		t.Fatalf("seeds %d: %v", len(activeSeeds), err)
	}
	activeKeywords, err := keywords.FindActive(ctx, model.SourceThreads)
	if err != nil || len(activeKeywords) != 125 {
		t.Fatalf("keywords %d: %v", len(activeKeywords), err)
	}
}

// TestRunIndexesPreserveDirtyData checks failed bootstrap never deletes commands.
func TestRunIndexesPreserveDirtyData(t *testing.T) {
	if err := EnsureRunIndexes(context.Background(), nil); err == nil {
		t.Fatal("accepted nil database")
	}
	if _, err := NewRunRepository(nil); err == nil {
		t.Fatal("accepted nil database")
	}
	_, collection := newIntegrationRepository(t)
	db := collection.Database()
	ctx := context.Background()
	for index := 1; index <= 2; index++ {
		run := runFixture(index)
		run.CommandID = runFixture(1).CommandID
		if _, err := db.Collection(runsCollection).InsertOne(ctx, run); err != nil {
			t.Fatal(err)
		}
	}
	if err := EnsureRunIndexes(ctx, db); err == nil {
		t.Fatal("accepted dirty data")
	}
	count, err := db.Collection(runsCollection).CountDocuments(ctx, bson.M{})
	if err != nil || count != 2 {
		t.Fatalf("bootstrap removed records %d %v", count, err)
	}
}
