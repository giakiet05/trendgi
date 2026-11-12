package pipelinemongo

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const (
	completedRun = "01a1caae-801b-76a5-b71a-cbb2881c6a78"
	itemA        = "4f6e0f6e-3b1a-5c3d-8e2f-0a1b2c3d4e5f"
	itemB        = "5f6e0f6e-3b1a-5c3d-8e2f-0a1b2c3d4e5f"
	docA         = "6f6e0f6e-3b1a-5c3d-8e2f-0a1b2c3d4e5f"
	docB         = "7f6e0f6e-3b1a-5c3d-8e2f-0a1b2c3d4e5f"
)

// newIntegrationRepository seeds an isolated database with documents shaped exactly
// like the Python Processor writes them (int32 counters, raw ISO strings in observations).
func newIntegrationRepository(t *testing.T) *DocumentRepository {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("processor_read_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Errorf("drop database: %v", err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Errorf("disconnect: %v", err)
		}
	})
	ctx := context.Background()
	base := time.Date(2026, 11, 11, 8, 0, 0, 0, time.UTC)
	insert := func(collection string, documents ...any) {
		if _, err := database.Collection(collection).InsertMany(ctx, documents); err != nil {
			t.Fatalf("seed %s: %v", collection, err)
		}
	}
	insert(itemsCollection, bson.M{"_id": itemA, "source": "news", "external_id": "a", "content_type": "article", "canonical_url": "https://x.vn/a",
		"published_at": nil, "author_external_id": "vnexpress", "first_seen_at": base, "last_seen_at": base.Add(time.Minute),
		"observation_count": int32(2), "latest_observation_id": "obs-a2", "topic_membership": nil})
	insert(documentsCollection,
		bson.M{"_id": docA, "content_item_id": itemA, "preprocessing_version": "v1", "observation_id": "obs-a2", "source": "news",
			"published_at": nil, "collected_at": base.Add(time.Minute), "analysis_text": "Giá vàng (SJC) tăng mạnh", "text_parts": bson.A{bson.M{"part": "title", "observation_id": "obs-a2"}},
			"char_length": int32(24), "flags": bson.M{"empty_text": false, "short_text": false}, "built_by_run_id": completedRun, "built_at": base},
		bson.M{"_id": docB, "content_item_id": itemB, "preprocessing_version": "v1", "observation_id": "obs-b1", "source": "tiktok",
			"published_at": base, "collected_at": base, "analysis_text": "", "text_parts": bson.A{},
			"char_length": int32(0), "flags": bson.M{"empty_text": true, "short_text": false}, "built_by_run_id": completedRun, "built_at": base},
	)
	insert(observationsCollection,
		bson.M{"_id": "obs-a1", "content_item_id": itemA, "url": "https://x.vn/a", "published_at": nil, "collected_at": "2026-11-11T08:00:00Z",
			"content": bson.M{"title": "Giá vàng", "text": nil, "tags": nil, "language": "vi", "media": nil, "media_completeness": "UNKNOWN"},
			"author":  bson.M{"external_id": "vnexpress", "username": nil, "display_name": "VnExpress", "followers": nil, "verified": nil},
			"metrics": nil, "discovery": bson.M{"method": "rss", "scope": "seed", "target": "https://x.vn/rss", "query": nil},
			"source_specific": bson.M{"rss": bson.M{"feed_urls": bson.A{"x"}}}, "kafka": bson.M{"topic": "raw-news", "partition": int32(0), "offset": int32(0)}},
		bson.M{"_id": "obs-a2", "content_item_id": itemA, "url": "https://x.vn/a", "published_at": nil, "collected_at": "2026-11-11T08:01:00Z",
			"content": bson.M{"title": "Giá vàng (SJC) tăng mạnh", "text": nil, "tags": nil, "language": "vi",
				"transcript": bson.M{"status": "FAILED", "language": nil, "is_generated": nil, "provenance": nil, "observed_at": "x", "text": nil, "error_code": "TIMEOUT"}},
			"author":    bson.M{"external_id": "vnexpress", "username": nil, "display_name": "VnExpress", "followers": nil, "verified": nil},
			"metrics":   bson.M{"observed_at": "2026-11-11T08:01:00Z", "method": "public_web", "views": int64(10), "likes": nil, "comments": nil, "shares": nil, "reposts": nil, "quotes": nil, "saves": nil},
			"discovery": bson.M{"method": "rss", "scope": "seed", "target": nil, "query": nil}, "kafka": bson.M{"topic": "raw-news", "partition": int32(0), "offset": int32(1)}},
	)
	repository, err := NewDocumentRepository(database)
	if err != nil {
		t.Fatalf("create repository: %v", err)
	}
	return repository
}

func TestDocumentRepositorySummary(t *testing.T) {
	repository := newIntegrationRepository(t)
	ctx := context.Background()

	summary, err := repository.Summary(ctx)
	if err != nil {
		t.Fatalf("summary: %v", err)
	}
	if summary.Items != 1 || summary.Observations != 2 || len(summary.Documents) != 1 || summary.Documents[0].Documents != 2 || summary.Documents[0].EmptyText != 1 {
		t.Fatalf("summary = %+v", summary)
	}
}

func TestDocumentRepositoryFiltersAndDetail(t *testing.T) {
	repository := newIntegrationRepository(t)
	ctx := context.Background()
	query := func(o model.DocumentListOptions) model.Page[model.ItemDocument] {
		t.Helper()
		o.PageNumber, o.PageSize = 1, 10
		page, err := repository.ListDocuments(ctx, o)
		if err != nil {
			t.Fatalf("list %+v: %v", o, err)
		}
		return page
	}
	if page := query(model.DocumentListOptions{}); page.TotalItems != 2 || page.Items[0].ID != docA {
		t.Fatalf("default order = %+v", page)
	}
	if page := query(model.DocumentListOptions{Flag: "empty_text"}); page.TotalItems != 1 || page.Items[0].ID != docB {
		t.Fatalf("flag filter = %+v", page)
	}
	if page := query(model.DocumentListOptions{Search: "(sjc)"}); page.TotalItems != 1 || page.Items[0].ID != docA {
		t.Fatalf("regex metacharacters must match literally, case-insensitively: %+v", page)
	}
	if page := query(model.DocumentListOptions{Search: ".*"}); page.TotalItems != 0 {
		t.Fatalf("search must not be a regex: %+v", page)
	}
	if page := query(model.DocumentListOptions{Source: "tiktok", Version: "v1", RunID: completedRun}); page.TotalItems != 1 {
		t.Fatalf("combined filter = %+v", page)
	}

	detail, err := repository.GetDocument(ctx, docA)
	if err != nil {
		t.Fatalf("detail: %v", err)
	}
	if detail.Item == nil || detail.Item.ObservationCount != 2 || len(detail.Observations) != 2 || detail.Observations[0].ID != "obs-a2" {
		t.Fatalf("detail = %+v", detail)
	}
	if detail.Observations[0].Content.Transcript.Status != "FAILED" || *detail.Observations[0].Metrics.Views != 10 || detail.Observations[1].Metrics != nil {
		t.Fatalf("observation fields = %+v", detail.Observations)
	}
	orphan, err := repository.GetDocument(ctx, docB)
	if err != nil || orphan.Item != nil || len(orphan.Observations) != 0 {
		t.Fatalf("document without item = %+v, err = %v", orphan, err)
	}
	if _, err := repository.GetDocument(ctx, "8f6e0f6e-3b1a-5c3d-8e2f-0a1b2c3d4e5f"); !errors.Is(err, model.ErrDocumentNotFound) {
		t.Fatalf("missing document err = %v", err)
	}
}

func TestDocumentRepositoryReportsUnavailableDatabase(t *testing.T) {
	client, err := mongo.Connect(options.Client().ApplyURI("mongodb://127.0.0.1:1").SetServerSelectionTimeout(200 * time.Millisecond))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	t.Cleanup(func() {
		if err := client.Disconnect(context.Background()); err != nil {
			t.Logf("disconnect unreachable client: %v", err)
		}
	})
	repository, err := NewDocumentRepository(client.Database("unavailable"))
	if err != nil {
		t.Fatalf("create repository: %v", err)
	}
	if _, err := repository.GetDocument(context.Background(), docA); !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("expected database unavailable, got %v", err)
	}
}
