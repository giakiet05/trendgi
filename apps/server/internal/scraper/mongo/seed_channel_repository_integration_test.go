package scrapermongo

import (
	"context"
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestSeedRepositoryCRUD verifies index reruns, listing, replacement, and ownership.
func TestSeedRepositoryCRUD(t *testing.T) {
	repository := newSeedIntegrationRepository(t)
	ctx := context.Background()
	for index := 1; index <= 3; index++ {
		seed := mongoSeedFixture(index, model.SourceThreads, "same name")
		seed.IsActive = index != 2
		if _, err := repository.Create(ctx, seed); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := repository.Create(ctx, mongoSeedFixture(4, model.SourceTikTok, "same name")); err != nil {
		t.Fatal(err)
	}
	query := model.SeedChannelListOptions{PageNumber: 1, PageSize: 1, Sort: model.SeedChannelSortDisplayName}
	page, err := repository.List(ctx, model.SourceThreads, query)
	if err != nil {
		t.Fatal(err)
	}
	if page.TotalItems != 3 || len(page.Items) != 1 || page.Items[0].ID != mongoSeedFixture(1, model.SourceThreads, "").ID {
		t.Fatalf("unexpected first page: %#v", page)
	}
	query.PageNumber = 2
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil {
		t.Fatal(err)
	}
	if page.Items[0].ID != mongoSeedFixture(2, model.SourceThreads, "").ID {
		t.Fatalf("unstable tie-break: %#v", page)
	}
	active := false
	query.PageNumber, query.PageSize, query.IsActive = 1, 20, &active
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil {
		t.Fatal(err)
	}
	if page.TotalItems != 1 || len(page.Items) != 1 || page.Items[0].IsActive {
		t.Fatalf("inactive filter failed: %#v", page)
	}
	query.PageNumber = 10
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Items) != 0 || page.TotalItems != 1 {
		t.Fatalf("unexpected empty page: %#v", page)
	}

	original := mongoSeedFixture(1, model.SourceThreads, "same name")
	updated, err := repository.Replace(ctx, model.SourceThreads, original.ID, model.SeedChannelReplacement{
		TargetKey: "renamed_target", DisplayName: "Renamed", IsActive: false,
	})
	if err != nil {
		t.Fatal(err)
	}
	if updated.ID != original.ID || updated.Source != original.Source || !updated.CreatedAt.Equal(original.CreatedAt) || !updated.UpdatedAt.After(original.UpdatedAt) || updated.IsActive || updated.TargetKey != "renamed_target" {
		t.Fatalf("replacement changed identity or missed fields: %#v", updated)
	}
	_, err = repository.Replace(ctx, model.SourceNews, original.ID, model.SeedChannelReplacement{TargetKey: "wrong_source"})
	if !errors.Is(err, model.ErrSeedChannelNotFound) {
		t.Fatalf("cross-source replacement allowed: %v", err)
	}
	_, err = repository.Replace(ctx, model.SourceThreads, "019a0000-0000-7000-8000-999999999999", model.SeedChannelReplacement{TargetKey: "missing"})
	if !errors.Is(err, model.ErrSeedChannelNotFound) {
		t.Fatalf("expected not found: %v", err)
	}
}

// TestSeedRepositoryDuplicates verifies unique targets on create and replace.
func TestSeedRepositoryDuplicates(t *testing.T) {
	repository := newSeedIntegrationRepository(t)
	ctx := context.Background()
	first := mongoSeedFixture(1, model.SourceThreads, "First")
	second := mongoSeedFixture(2, model.SourceThreads, "Second")
	if _, err := repository.Create(ctx, first); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.Create(ctx, second); err != nil {
		t.Fatal(err)
	}
	duplicate := mongoSeedFixture(3, model.SourceThreads, "Duplicate")
	duplicate.TargetKey = first.TargetKey
	if _, err := repository.Create(ctx, duplicate); !errors.Is(err, model.ErrDuplicateSeedChannel) {
		t.Fatalf("expected duplicate create: %v", err)
	}
	if _, err := repository.Replace(ctx, model.SourceThreads, second.ID, model.SeedChannelReplacement{TargetKey: first.TargetKey}); !errors.Is(err, model.ErrDuplicateSeedChannel) {
		t.Fatalf("expected duplicate replacement: %v", err)
	}
	duplicate.Source = model.SourceTikTok
	if _, err := repository.Create(ctx, duplicate); err != nil {
		t.Fatalf("same target on another source must be allowed: %v", err)
	}
}

// TestSeedRepositoryConcurrentDuplicate verifies the index protects racing inserts.
func TestSeedRepositoryConcurrentDuplicate(t *testing.T) {
	repository := newSeedIntegrationRepository(t)
	var wait sync.WaitGroup
	results := make(chan error, 2)
	start := make(chan struct{})
	for index := 1; index <= 2; index++ {
		wait.Add(1)
		go func(index int) {
			defer wait.Done()
			<-start
			seed := mongoSeedFixture(index, model.SourceThreads, "Name")
			seed.TargetKey = "same_target"
			_, err := repository.Create(context.Background(), seed)
			results <- err
		}(index)
	}
	close(start)
	wait.Wait()
	close(results)
	successes, duplicates := 0, 0
	for err := range results {
		switch {
		case err == nil:
			successes++
		case errors.Is(err, model.ErrDuplicateSeedChannel):
			duplicates++
		default:
			t.Fatalf("unexpected insert failure: %v", err)
		}
	}
	if successes != 1 || duplicates != 1 {
		t.Fatalf("expected one insert/one duplicate, got %d/%d", successes, duplicates)
	}
}

// TestSeedRepositorySourceConfigs verifies BSON config shapes and null clearing.
func TestSeedRepositorySourceConfigs(t *testing.T) {
	repository := newSeedIntegrationRepository(t)
	group, rss := "news", "https://example.com/rss"
	for _, seed := range []model.SeedChannel{
		{ID: "019a0000-0000-7000-8000-000000000001", Source: model.SourceYouTube, TargetKey: "UCabsTV34JwALXKGMqHpvUiA", DisplayName: "YouTube", ChannelConfig: &model.SeedChannelConfig{Group: &group}},
		{ID: "019a0000-0000-7000-8000-000000000002", Source: model.SourceNews, TargetKey: "news", DisplayName: "News", ChannelConfig: &model.SeedChannelConfig{PublisherID: "example.com", RSSIndexURL: &rss, FeedURLs: []string{"https://example.com/feed"}}},
	} {
		if _, err := repository.Create(context.Background(), seed); err != nil {
			t.Fatal(err)
		}
		page, err := repository.List(context.Background(), seed.Source, model.SeedChannelListOptions{PageNumber: 1, PageSize: 20, Sort: model.SeedChannelSortCreatedAt})
		if err != nil {
			t.Fatal(err)
		}
		if len(page.Items) != 1 || page.Items[0].ChannelConfig == nil {
			t.Fatalf("lost channel config: %#v", page)
		}
	}
	updated, err := repository.Replace(context.Background(), model.SourceYouTube, "019a0000-0000-7000-8000-000000000001", model.SeedChannelReplacement{
		TargetKey: "UCabsTV34JwALXKGMqHpvUiA", DisplayName: "YouTube", ChannelConfig: nil,
	})
	if err != nil || updated.ChannelConfig != nil {
		t.Fatalf("failed to clear config: %#v, %v", updated, err)
	}
}

// TestSeedRepositoryOutageAndCancellation verifies infrastructure error mapping.
func TestSeedRepositoryOutageAndCancellation(t *testing.T) {
	client, err := mongo.Connect(options.Client().ApplyURI("mongodb://127.0.0.1:1").SetServerSelectionTimeout(30 * time.Millisecond))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := client.Disconnect(context.Background()); err != nil {
			t.Error(err)
		}
	})
	repository, err := NewSeedChannelRepository(client.Database("seed_outage_test"))
	if err != nil {
		t.Fatal(err)
	}
	query := model.SeedChannelListOptions{PageNumber: 1, PageSize: 20, Sort: model.SeedChannelSortDisplayName}
	_, err = repository.List(context.Background(), model.SourceThreads, query)
	if !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("expected unavailable list: %v", err)
	}
	_, err = repository.Create(context.Background(), mongoSeedFixture(1, model.SourceThreads, "Name"))
	if !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("expected unavailable create: %v", err)
	}
	_, err = repository.Replace(context.Background(), model.SourceThreads, "missing", model.SeedChannelReplacement{})
	if !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("expected unavailable replace: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, err = repository.List(ctx, model.SourceThreads, query)
	if !errors.Is(err, context.Canceled) || errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("lost caller cancellation: %v", err)
	}
}

// TestSeedIndexesRejectDirtyData verifies bootstrap never drops duplicate records.
func TestSeedIndexesRejectDirtyData(t *testing.T) {
	_, collection := newIntegrationRepository(t)
	database := collection.Database()
	seeds := database.Collection(seedChannelsCollection)
	for index := 1; index <= 2; index++ {
		if _, err := seeds.InsertOne(context.Background(), bson.M{"_id": index, "source": "threads", "target_key": "duplicate"}); err != nil {
			t.Fatal(err)
		}
	}
	if err := EnsureSeedChannelIndexes(context.Background(), database); err == nil {
		t.Fatal("expected dirty-data index failure")
	}
	count, err := seeds.CountDocuments(context.Background(), bson.M{})
	if err != nil || count != 2 {
		t.Fatalf("bootstrap changed records: %d %v", count, err)
	}
}

// newSeedIntegrationRepository creates an isolated indexed MongoDB collection.
func newSeedIntegrationRepository(t *testing.T) *SeedChannelRepository {
	t.Helper()
	_, collection := newIntegrationRepository(t)
	database := collection.Database()
	for index := 0; index < 2; index++ {
		if err := EnsureSeedChannelIndexes(context.Background(), database); err != nil {
			t.Fatal(err)
		}
	}
	repository, err := NewSeedChannelRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	return repository
}

// mongoSeedFixture returns a deterministic identity and unique target for tests.
func mongoSeedFixture(index int, source model.Source, name string) model.SeedChannel {
	created := time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC)
	return model.SeedChannel{
		ID: fmt.Sprintf("019a0000-0000-7000-8000-%012d", index), Source: source,
		TargetKey: fmt.Sprintf("target_%d", index), DisplayName: name, IsActive: true,
		CreatedAt: created, UpdatedAt: created,
	}
}

// TestSeedRepositoryCrawls joins crawl states to the listed seeds and filters by them.
func TestSeedRepositoryCrawls(t *testing.T) {
	repository := newSeedIntegrationRepository(t)
	ctx, now := context.Background(), time.Now().UTC().Truncate(time.Millisecond)
	for index := 1; index <= 5; index++ {
		if _, err := repository.Create(ctx, mongoSeedFixture(index, model.SourceThreads, fmt.Sprintf("seed %d", index))); err != nil {
			t.Fatal(err)
		}
	}
	state := func(key string, change func(*model.CrawlState)) model.CrawlState {
		item := model.CrawlState{ID: model.CrawlStateID(model.SourceThreads, model.TargetKindSeed, key), Source: model.SourceThreads, Kind: model.TargetKindSeed, Key: key, NextDueAt: now, UpdatedAt: now}
		change(&item)
		return item
	}
	queue, err := NewQueueRepository(repository.collection.Database())
	if err != nil {
		t.Fatal(err)
	}
	if err := queue.SaveStates(ctx, []model.CrawlState{
		state("target_1", func(s *model.CrawlState) { s.ConsecutiveFailures, s.LastError = 2, "CONTENT_UNAVAILABLE" }),
		state("target_2", func(s *model.CrawlState) { s.LastSuccessAt = &now }),
		state("target_3", func(s *model.CrawlState) { s.LastSuccessAt, s.LatestPublishedAt, s.Dormant = &now, &now, true }),
		state("target_4", func(s *model.CrawlState) {}),
	}); err != nil {
		t.Fatal(err)
	}
	query := model.SeedChannelListOptions{PageNumber: 1, PageSize: 10, Sort: model.SeedChannelSortDisplayName}
	page, err := repository.List(ctx, model.SourceThreads, query)
	if err != nil || len(page.Items) != 5 || page.Items[0].Crawl == nil || page.Items[0].Crawl.LastError != "CONTENT_UNAVAILABLE" || page.Items[4].Crawl != nil {
		t.Fatalf("page = %+v, %v", page, err)
	}
	for filter, want := range map[model.SeedCrawlFilter]string{model.SeedCrawlFailing: "target_1", model.SeedCrawlSilent: "target_2", model.SeedCrawlDormant: "target_3"} {
		query.Crawl = filter
		page, err := repository.List(ctx, model.SourceThreads, query)
		if err != nil || page.TotalItems != 1 || page.Items[0].TargetKey != want {
			t.Fatalf("%s: page = %+v, %v", filter, page, err)
		}
		if page, err := repository.List(ctx, model.SourceTikTok, query); err != nil || page.TotalItems != 0 {
			t.Fatalf("%s of another source: %+v, %v", filter, page, err)
		}
	}
}
