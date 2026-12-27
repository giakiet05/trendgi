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

// TestRunRepositoryDays sums runs by local day and source and lists the runs behind one sum.
func TestRunRepositoryDays(t *testing.T) {
	repo := newRunIntegrationRepository(t)
	ctx := context.Background()
	// 17:00 UTC is midnight in Vietnam, so the first two runs belong to different local days.
	midnight := time.Date(2026, 12, 24, 17, 0, 0, 0, time.UTC)
	// The runs of the second local day are, in order: manual, schedule slot, queue batch.
	origins := map[int]model.RunTrigger{3: model.TriggerScheduled, 4: model.TriggerQueue}
	add := func(index int, source model.Source, at time.Time, status model.RunStatus, minutes int, paused int64) {
		run := runFixture(index)
		run.Source, run.RequestedAt, run.Status, run.PausedDurationMs = source, at, status, paused
		switch origins[index] {
		case model.TriggerQueue:
			run.Trigger, run.Queued = model.TriggerScheduled, true
		case model.TriggerScheduled:
			run.Trigger = model.TriggerScheduled
		}
		run.Counts = model.RunCounts{TargetsRequested: 25, TargetsFailed: 1, TargetsNotAttempted: 2, ItemsPublished: 100}
		if minutes > 0 {
			end := at.Add(time.Duration(minutes) * time.Minute)
			run.StartedAt, run.FinishedAt = &at, &end
		}
		if _, _, err := repo.Create(ctx, run); err != nil {
			t.Fatal(err)
		}
	}
	add(1, model.SourceThreads, midnight.Add(-time.Minute), model.RunCompleted, 5, 0)
	add(2, model.SourceThreads, midnight, model.RunCompleted, 10, 60_000)
	add(3, model.SourceThreads, midnight.Add(time.Hour), model.RunFailed, 20, 0)
	add(4, model.SourceThreads, midnight.Add(2*time.Hour), model.RunRunning, 0, 0)
	add(5, model.SourceFacebook, midnight.Add(time.Hour), model.RunCompleted, 1, 0)

	query := model.RunListOptions{PageNumber: 1, PageSize: 2, Sort: "requested_at", Descending: true}
	page, err := repo.ListDays(ctx, query)
	if err != nil || page.TotalItems != 3 || len(page.Items) != 2 || page.Items[0].Source != model.SourceFacebook {
		t.Fatalf("page = %+v, %v", page, err)
	}
	got := page.Items[1]
	got.LastRequestedAt = got.LastRequestedAt.UTC()
	want := model.RunDay{Day: "2026-12-25", Source: model.SourceThreads, Runs: 3, Active: 1, Completed: 1, Failed: 1, Manual: 1, Scheduled: 1, Queued: 1, TargetsRequested: 75, TargetsFailed: 3,
		TargetsNotAttempted: 6, ItemsPublished: 300, LastRequestedAt: midnight.Add(2 * time.Hour), DurationMs: (29 * time.Minute).Milliseconds()}
	if got != want {
		t.Fatalf("day = %+v, want %+v", got, want)
	}
	query.PageNumber = 2
	if page, err := repo.ListDays(ctx, query); err != nil || len(page.Items) != 1 || page.Items[0].Day != "2026-12-24" {
		t.Fatalf("second page = %+v, %v", page, err)
	}
	source := model.SourceThreads
	query = model.RunListOptions{PageNumber: 1, PageSize: 10, Sort: "requested_at", Source: &source, Day: "2026-12-25"}
	if page, err := repo.List(ctx, query); err != nil || page.TotalItems != 3 {
		t.Fatalf("runs of the day = %+v, %v", page, err)
	}
	for trigger, want := range map[model.RunTrigger]int{model.TriggerManual: 2, model.TriggerScheduled: 3, model.TriggerQueue: 4} {
		query.Trigger = &trigger
		page, err := repo.List(ctx, query)
		if err != nil || page.TotalItems != 1 || page.Items[0].ID != runFixture(want).ID || page.Items[0].Origin() != trigger {
			t.Fatalf("%s runs = %+v, %v", trigger, page, err)
		}
	}
	query.Trigger = nil
	query.Day = "2026-12-20"
	if page, err := repo.ListDays(ctx, query); err != nil || page.TotalItems != 0 || page.Items == nil {
		t.Fatalf("empty day = %+v, %v", page, err)
	}
}
