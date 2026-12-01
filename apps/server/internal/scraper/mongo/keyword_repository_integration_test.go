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

// TestKeywordRepositoryCRUD verifies BSON shape, stable paging, filtering, and ownership.
func TestKeywordRepositoryCRUD(t *testing.T) {
	repository := newKeywordIntegrationRepository(t)
	ctx := context.Background()
	first := mongoKeywordFixture(1, model.SourceThreads)
	second := mongoKeywordFixture(2, model.SourceThreads)
	topicID := "019a0000-0000-7000-8000-000000000099"
	second.Origin = model.KeywordOrigin{Type: model.KeywordOriginTopic, TopicID: &topicID}
	second.IsActive = false
	for _, keyword := range []model.ScraperKeyword{first, second, mongoKeywordFixture(3, model.SourceTikTok)} {
		if _, err := repository.Create(ctx, keyword); err != nil {
			t.Fatal(err)
		}
	}
	var raw bson.Raw
	if err := repository.collection.FindOne(ctx, bson.M{"_id": first.ID}).Decode(&raw); err != nil {
		t.Fatal(err)
	}
	if raw.Lookup("source").StringValue() != "threads" || raw.Lookup("origin", "type").StringValue() != "USER" {
		t.Fatalf("incorrect BSON mapping: %#v", raw)
	}
	if raw.Lookup("origin", "topic_id").Type != bson.TypeNull {
		t.Fatal("user origin must persist explicit null topic_id")
	}
	query := model.KeywordListOptions{PageNumber: 1, PageSize: 1, Sort: model.KeywordSortCreatedAt}
	page, err := repository.List(ctx, model.SourceThreads, query)
	if err != nil || page.TotalItems != 2 || len(page.Items) != 1 || page.Items[0].ID != first.ID {
		t.Fatalf("unexpected page: %#v %v", page, err)
	}
	query.PageNumber = 2
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil || len(page.Items) != 1 || page.Items[0].ID != second.ID {
		t.Fatalf("unstable tie-break: %#v %v", page, err)
	}
	active, topic := false, model.KeywordOriginTopic
	query.PageNumber, query.PageSize, query.IsActive, query.Origin = 1, 20, &active, &topic
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil || page.TotalItems != 1 || len(page.Items) != 1 || page.Items[0].Origin.TopicID == nil || *page.Items[0].Origin.TopicID != topicID {
		t.Fatalf("filter/provenance failed: %#v %v", page, err)
	}
	query.PageNumber = 10
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil || page.TotalItems != 1 || len(page.Items) != 0 {
		t.Fatalf("invalid empty page: %#v %v", page, err)
	}
	query = model.KeywordListOptions{PageNumber: 1, PageSize: 20, Sort: model.KeywordSortQuery, Descending: true}
	page, err = repository.List(ctx, model.SourceThreads, query)
	if err != nil || len(page.Items) != 2 || page.Items[0].ID != second.ID {
		t.Fatalf("descending sort failed: %#v %v", page, err)
	}
	updated, err := repository.Replace(ctx, model.SourceThreads, second.ID, model.KeywordReplacement{Query: "renamed", IsActive: true})
	if err != nil || updated.Query != "renamed" || !updated.IsActive || updated.ID != second.ID || updated.Source != second.Source || !updated.CreatedAt.Equal(second.CreatedAt) || !updated.UpdatedAt.After(second.UpdatedAt) || updated.Origin.Type != model.KeywordOriginTopic || updated.Origin.TopicID == nil || *updated.Origin.TopicID != topicID {
		t.Fatalf("replacement changed immutable data: %#v %v", updated, err)
	}
	for _, test := range []struct {
		source model.Source
		id     string
	}{{model.SourceTikTok, second.ID}, {model.SourceThreads, "missing"}} {
		if _, err := repository.Replace(ctx, test.source, test.id, model.KeywordReplacement{Query: "x"}); !errors.Is(err, model.ErrKeywordNotFound) {
			t.Fatalf("expected source-scoped not found: %v", err)
		}
	}
}

// TestKeywordRepositoryDuplicates verifies unique query enforcement on create and PUT.
func TestKeywordRepositoryDuplicates(t *testing.T) {
	repository := newKeywordIntegrationRepository(t)
	ctx := context.Background()
	first, second := mongoKeywordFixture(1, model.SourceThreads), mongoKeywordFixture(2, model.SourceThreads)
	for _, keyword := range []model.ScraperKeyword{first, second} {
		if _, err := repository.Create(ctx, keyword); err != nil {
			t.Fatal(err)
		}
	}
	duplicate := mongoKeywordFixture(3, model.SourceThreads)
	duplicate.Query = first.Query
	if _, err := repository.Create(ctx, duplicate); !errors.Is(err, model.ErrDuplicateKeyword) || !mongo.IsDuplicateKeyError(err) {
		t.Fatalf("lost duplicate classification/cause: %v", err)
	}
	if _, err := repository.Replace(ctx, model.SourceThreads, second.ID, model.KeywordReplacement{Query: first.Query}); !errors.Is(err, model.ErrDuplicateKeyword) {
		t.Fatalf("expected duplicate PUT: %v", err)
	}
	duplicate.Source = model.SourceYouTube
	if _, err := repository.Create(ctx, duplicate); err != nil {
		t.Fatalf("same query on another source must work: %v", err)
	}
}

// TestKeywordRepositoryConcurrentDuplicate verifies the index resolves racing inserts.
func TestKeywordRepositoryConcurrentDuplicate(t *testing.T) {
	repository := newKeywordIntegrationRepository(t)
	var wait sync.WaitGroup
	results := make(chan error, 2)
	for index := 1; index <= 2; index++ {
		wait.Add(1)
		go func() {
			defer wait.Done()
			keyword := mongoKeywordFixture(index, model.SourceThreads)
			keyword.Query = "same"
			_, err := repository.Create(context.Background(), keyword)
			results <- err
		}()
	}
	wait.Wait()
	close(results)
	successes, duplicates := 0, 0
	for err := range results {
		switch {
		case err == nil:
			successes++
		case errors.Is(err, model.ErrDuplicateKeyword):
			duplicates++
		default:
			t.Fatal(err)
		}
	}
	if successes != 1 || duplicates != 1 {
		t.Fatalf("expected one insert and one conflict, got %d/%d", successes, duplicates)
	}
}

// TestKeywordIndexesRejectDirtyData ensures failed bootstrap preserves all records.
func TestKeywordIndexesRejectDirtyData(t *testing.T) {
	if err := EnsureKeywordIndexes(context.Background(), nil); err == nil {
		t.Fatal("accepted nil database")
	}
	_, collection := newIntegrationRepository(t)
	database := collection.Database()
	keywords := database.Collection(keywordsCollection)
	for index := 1; index <= 2; index++ {
		if _, err := keywords.InsertOne(context.Background(), bson.M{"_id": index, "source": "threads", "query": "duplicate"}); err != nil {
			t.Fatal(err)
		}
	}
	if err := EnsureKeywordIndexes(context.Background(), database); err == nil {
		t.Fatal("accepted dirty data")
	}
	count, err := keywords.CountDocuments(context.Background(), bson.M{})
	if err != nil || count != 2 {
		t.Fatalf("bootstrap removed records: %d %v", count, err)
	}
}

// TestKeywordRepositoryOutageAndCancellation checks all operations retain error identity.
func TestKeywordRepositoryOutageAndCancellation(t *testing.T) {
	if _, err := NewKeywordRepository(nil); err == nil {
		t.Fatal("accepted nil database")
	}
	client, err := mongo.Connect(options.Client().ApplyURI("mongodb://127.0.0.1:1").SetServerSelectionTimeout(30 * time.Millisecond))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := client.Disconnect(context.Background()); err != nil {
			t.Error(err)
		}
	})
	repository, err := NewKeywordRepository(client.Database("keyword_outage_test"))
	if err != nil {
		t.Fatal(err)
	}
	query := model.KeywordListOptions{PageNumber: 1, PageSize: 20, Sort: model.KeywordSortQuery}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	for _, test := range []struct {
		ctx  context.Context
		want error
	}{{context.Background(), model.ErrDatabaseUnavailable}, {ctx, context.Canceled}} {
		_, listErr := repository.List(test.ctx, model.SourceThreads, query)
		_, createErr := repository.Create(test.ctx, mongoKeywordFixture(1, model.SourceThreads))
		_, replaceErr := repository.Replace(test.ctx, model.SourceThreads, "missing", model.KeywordReplacement{})
		for _, err := range []error{listErr, createErr, replaceErr} {
			if !errors.Is(err, test.want) {
				t.Fatalf("expected %v, got %v", test.want, err)
			}
		}
	}
	if _, err := repository.List(context.Background(), model.SourceThreads, model.KeywordListOptions{}); err == nil || errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("invalid options reached database: %v", err)
	}
}

// newKeywordIntegrationRepository creates an isolated database and reruns its index.
func newKeywordIntegrationRepository(t *testing.T) *KeywordRepository {
	t.Helper()
	_, collection := newIntegrationRepository(t)
	for index := 0; index < 2; index++ {
		if err := EnsureKeywordIndexes(context.Background(), collection.Database()); err != nil {
			t.Fatal(err)
		}
	}
	repository, err := NewKeywordRepository(collection.Database())
	if err != nil {
		t.Fatal(err)
	}
	return repository
}

// mongoKeywordFixture returns a deterministic model suitable for BSON round trips.
func mongoKeywordFixture(index int, source model.Source) model.ScraperKeyword {
	created := time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC)
	return model.ScraperKeyword{ID: fmt.Sprintf("019a0000-0000-7000-8000-%012d", index), Source: source, Query: fmt.Sprintf("keyword_%d", index), Origin: model.KeywordOrigin{Type: model.KeywordOriginUser}, IsActive: true, CreatedAt: created, UpdatedAt: created}
}

// TestKeywordLifecycleFields verifies the sweep's save, activation reset, manual stop and delete.
func TestKeywordLifecycleFields(t *testing.T) {
	repository := newKeywordIntegrationRepository(t)
	ctx := context.Background()
	keyword := mongoKeywordFixture(1, model.SourceTikTok)
	if _, err := repository.Create(ctx, keyword); err != nil {
		t.Fatal(err)
	}
	stopped := time.Date(2026, 11, 30, 10, 0, 0, 0, time.UTC)
	keyword.IsActive, keyword.DisabledAt, keyword.DisabledReason = false, &stopped, model.KeywordStopEmptyCrawls
	keyword.EmptyCrawls, keyword.ItemsIntoTopic, keyword.EvaluatedUntil, keyword.UpdatedAt = 4, 7, &stopped, stopped
	if err := repository.SaveLifecycle(ctx, keyword); err != nil {
		t.Fatal(err)
	}
	all, err := repository.FindAll(ctx)
	if err != nil || len(all) != 1 || all[0].IsActive || all[0].DisabledReason != model.KeywordStopEmptyCrawls || all[0].EmptyCrawls != 4 ||
		all[0].ItemsIntoTopic != 7 || all[0].EvaluatedUntil == nil {
		t.Fatalf("saved lifecycle = %+v, err = %v", all, err)
	}
	expires := time.Date(2026, 12, 5, 0, 0, 0, 0, time.UTC)
	active, err := repository.Replace(ctx, keyword.Source, keyword.ID, model.KeywordReplacement{Query: keyword.Query, IsActive: true, ExpiresAt: &expires})
	if err != nil || !active.IsActive || active.ActivatedAt == nil || active.DisabledAt != nil || active.DisabledReason != "" ||
		active.EmptyCrawls != 0 || active.ExpiresAt == nil || !active.ExpiresAt.Equal(expires) {
		t.Fatalf("activation = %+v, err = %v", active, err)
	}
	stoppedByAdmin, err := repository.Replace(ctx, keyword.Source, keyword.ID, model.KeywordReplacement{Query: keyword.Query, IsActive: false})
	if err != nil || stoppedByAdmin.DisabledReason != model.KeywordStopManual || stoppedByAdmin.ExpiresAt != nil {
		t.Fatalf("manual stop = %+v, err = %v", stoppedByAdmin, err)
	}
	if err := repository.Delete(ctx, keyword.ID); err != nil {
		t.Fatal(err)
	}
	if err := repository.Delete(ctx, keyword.ID); !errors.Is(err, model.ErrKeywordNotFound) {
		t.Fatalf("second delete = %v", err)
	}
}
