package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"os"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestConfigRepositoryNoOp preserves timestamps and revision while enforcing stale revisions.
func TestConfigRepositoryNoOp(t *testing.T) {
	repository, collection := newIntegrationRepository(t)
	original := integrationConfig(time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC))
	original.RuntimeOverrides = nil
	if _, err := collection.InsertOne(context.Background(), original); err != nil {
		t.Fatal(err)
	}
	for _, overrides := range []*model.RuntimeOverrides{nil, {}} {
		got, err := repository.Replace(context.Background(), original.Source, original.Revision, model.ConfigReplacement{IsEnabled: original.IsEnabled, Schedule: original.Schedule, RuntimeOverrides: overrides})
		if err != nil || got.Revision != original.Revision || !got.UpdatedAt.Equal(original.UpdatedAt) {
			t.Fatalf("no-op wrote config: %#v %v", got, err)
		}
	}
	if _, err := repository.Replace(context.Background(), original.Source, original.Revision-1, model.ConfigReplacement{IsEnabled: original.IsEnabled, Schedule: original.Schedule}); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("stale no-op accepted: %v", err)
	}
}

// TestConfigRepositoryFindAndReplace verifies BSON mapping and atomic replacement.
func TestConfigRepositoryFindAndReplace(t *testing.T) {
	repository, collection := newIntegrationRepository(t)
	createdAt := time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC)
	original := integrationConfig(createdAt)
	if _, err := collection.InsertOne(context.Background(), original); err != nil {
		t.Fatalf("insert scraper config fixture: %v", err)
	}

	found, err := repository.FindBySource(context.Background(), model.SourceThreads)
	if err != nil {
		t.Fatalf("find scraper config: %v", err)
	}
	if found.Source != model.SourceThreads || found.Revision != 3 {
		t.Fatalf("unexpected stored config: %#v", found)
	}

	updated, err := repository.Replace(
		context.Background(),
		model.SourceThreads,
		3,
		model.ConfigReplacement{
			IsEnabled: false,
			Schedule: model.Schedule{
				IsEnabled:       false,
				Timezone:        "Asia/Ho_Chi_Minh",
				AnchorTime:      "07:00",
				IntervalMinutes: 45,
			},
			RuntimeOverrides: nil,
		},
	)
	if err != nil {
		t.Fatalf("replace scraper config: %v", err)
	}
	if updated.IsEnabled || updated.RuntimeOverrides != nil || updated.Revision != 4 {
		t.Fatalf("unexpected replacement: %#v", updated)
	}
	if !updated.CreatedAt.Equal(createdAt) {
		t.Fatalf("created_at changed: got %s want %s", updated.CreatedAt, createdAt)
	}
	if !updated.UpdatedAt.After(original.UpdatedAt) {
		t.Fatalf("updated_at did not advance: %s", updated.UpdatedAt)
	}
}

// TestConfigRepositoryClassifiesMissingAndConflict verifies failed CAS outcomes.
func TestConfigRepositoryClassifiesMissingAndConflict(t *testing.T) {
	repository, collection := newIntegrationRepository(t)
	replacement := model.ConfigReplacement{
		IsEnabled: true,
		Schedule: model.Schedule{
			Timezone:        "Asia/Ho_Chi_Minh",
			AnchorTime:      "06:00",
			IntervalMinutes: 30,
		},
	}

	_, err := repository.Replace(context.Background(), model.SourceThreads, 1, replacement)
	if !errors.Is(err, model.ErrScraperNotFound) {
		t.Fatalf("expected missing error, got %v", err)
	}

	if _, err := collection.InsertOne(
		context.Background(),
		integrationConfig(time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC)),
	); err != nil {
		t.Fatalf("insert scraper config fixture: %v", err)
	}
	_, err = repository.Replace(context.Background(), model.SourceThreads, 2, replacement)
	if !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("expected revision conflict, got %v", err)
	}
}

// TestConfigRepositoryConcurrentReplaceAllowsOneWinner verifies optimistic locking.
func TestConfigRepositoryConcurrentReplaceAllowsOneWinner(t *testing.T) {
	repository, collection := newIntegrationRepository(t)
	config := integrationConfig(time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC))
	config.Revision = 1
	if _, err := collection.InsertOne(context.Background(), config); err != nil {
		t.Fatalf("insert scraper config fixture: %v", err)
	}

	var waitGroup sync.WaitGroup
	results := make(chan error, 2)
	for index := 0; index < 2; index++ {
		waitGroup.Add(1)
		go func(interval int) {
			defer waitGroup.Done()
			_, err := repository.Replace(
				context.Background(),
				model.SourceThreads,
				1,
				model.ConfigReplacement{
					IsEnabled: true,
					Schedule: model.Schedule{
						Timezone:        "Asia/Ho_Chi_Minh",
						AnchorTime:      "06:00",
						IntervalMinutes: interval,
					},
				},
			)
			results <- err
		}(30 + index)
	}
	waitGroup.Wait()
	close(results)

	successes := 0
	conflicts := 0
	for err := range results {
		switch {
		case err == nil:
			successes++
		case errors.Is(err, model.ErrConfigRevisionConflict):
			conflicts++
		default:
			t.Fatalf("unexpected concurrent replacement error: %v", err)
		}
	}
	if successes != 1 || conflicts != 1 {
		t.Fatalf("expected one success and one conflict, got %d and %d", successes, conflicts)
	}
}

// TestConfigRepositoryMapsUnavailableDatabase verifies stable outage classification.
func TestConfigRepositoryMapsUnavailableDatabase(t *testing.T) {
	client, err := mongo.Connect(
		options.Client().
			ApplyURI("mongodb://127.0.0.1:1").
			SetServerSelectionTimeout(50 * time.Millisecond),
	)
	if err != nil {
		t.Fatalf("create unavailable MongoDB client: %v", err)
	}
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		if err := client.Disconnect(ctx); err != nil {
			t.Errorf("disconnect unavailable MongoDB client: %v", err)
		}
	})

	repository, err := NewConfigRepository(client.Database("unavailable"))
	if err != nil {
		t.Fatalf("create scraper config repository: %v", err)
	}
	_, err = repository.FindBySource(context.Background(), model.SourceThreads)
	if !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("expected database unavailable, got %v", err)
	}
}

// newIntegrationRepository creates an isolated real-MongoDB repository.
func newIntegrationRepository(t *testing.T) (*ConfigRepository, *mongo.Collection) {
	t.Helper()

	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect to integration MongoDB: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := client.Ping(ctx, nil); err != nil {
		t.Fatalf("ping integration MongoDB: %v", err)
	}

	database := client.Database(fmt.Sprintf("trend_detection_test_%d", time.Now().UnixNano()))
	repository, err := NewConfigRepository(database)
	if err != nil {
		t.Fatalf("create scraper config repository: %v", err)
	}
	t.Cleanup(func() {
		cleanupCtx, cleanupCancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cleanupCancel()
		if err := database.Drop(cleanupCtx); err != nil {
			t.Errorf("drop integration database: %v", err)
		}
		if err := client.Disconnect(cleanupCtx); err != nil {
			t.Errorf("disconnect integration MongoDB: %v", err)
		}
	})

	return repository, database.Collection(scraperConfigsCollection)
}

// integrationConfig returns a complete MongoDB fixture.
func integrationConfig(createdAt time.Time) model.ScraperConfig {
	seedItemLimit := 100
	return model.ScraperConfig{
		Source:    model.SourceThreads,
		IsEnabled: true,
		Schedule: model.Schedule{
			IsEnabled:       true,
			Timezone:        "Asia/Ho_Chi_Minh",
			AnchorTime:      "06:00",
			IntervalMinutes: 30,
		},
		RuntimeOverrides: &model.RuntimeOverrides{SeedItemLimit: &seedItemLimit},
		Revision:         3,
		CreatedAt:        createdAt,
		UpdatedAt:        createdAt,
	}
}
