package pipelinemongo

import (
	"context"
	"fmt"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// devToolsDatabase connects to a fresh database, or skips without MONGODB_TEST_URI.
func devToolsDatabase(t *testing.T) *mongo.Database {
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
	database := client.Database(fmt.Sprintf("pipeline_devtools_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	return database
}

// insert writes documents into a collection or fails the test.
func insert(t *testing.T, database *mongo.Database, collection string, documents ...bson.M) {
	t.Helper()
	items := make([]any, len(documents))
	for i, document := range documents {
		items[i] = document
	}
	if _, err := database.Collection(collection).InsertMany(context.Background(), items); err != nil {
		t.Fatal(err)
	}
}

// count returns the documents of a collection matching filter.
func count(t *testing.T, database *mongo.Database, collection string, filter bson.M) int64 {
	t.Helper()
	n, err := database.Collection(collection).CountDocuments(context.Background(), filter)
	if err != nil {
		t.Fatal(err)
	}
	return n
}

// TestResetAnalyticsScopesAgainstMongo deletes live analytics first, keeps series data, then empties everything.
func TestResetAnalyticsScopesAgainstMongo(t *testing.T) {
	ctx := context.Background()
	database := devToolsDatabase(t)
	insert(t, database, "pipeline_runs", bson.M{"_id": "live-run", "parameters": bson.M{}}, bson.M{"_id": "series-run", "parameters": bson.M{"topic_namespace": "series-a"}})
	insert(t, database, "topics", bson.M{"_id": "t-live"}, bson.M{"_id": "t-series", "namespace": "series-a"})
	insert(t, database, "trends", bson.M{"_id": "tr-live", "namespace": nil}, bson.M{"_id": "tr-series", "namespace": "series-a"})
	insert(t, database, "topic_assignments", bson.M{"run_id": "live-run"}, bson.M{"run_id": "series-run"})
	insert(t, database, "run_documents", bson.M{"run_id": "live-run"}, bson.M{"run_id": "series-run"})
	insert(t, database, "run_cluster_maps", bson.M{"_id": "live-run", "run_id": "live-run"}, bson.M{"_id": "series-run", "run_id": "series-run"})
	insert(t, database, "topic_analyses", bson.M{"run_id": "live-run", "topic_id": "t-live"}, bson.M{"run_id": "series-run", "topic_id": "t-series"})
	insert(t, database, "trend_analyses", bson.M{"run_id": "live-run", "trend_id": "tr-live"}, bson.M{"run_id": "series-run", "trend_id": "tr-series"})
	insert(t, database, "keyword_proposals", bson.M{"topic_id": "t-live"}, bson.M{"topic_id": "t-series"})
	insert(t, database, "manual_actions", bson.M{"subject_id": "tr-live"}, bson.M{"subject_id": "t-series"})
	insert(t, database, "item_documents", bson.M{"_id": "d1"})
	insert(t, database, "document_embeddings", bson.M{"_id": "d1:k", "document_id": "d1"})
	repo, err := NewDevToolsRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	if at, err := repo.LatestResetAt(ctx); err != nil || at != nil {
		t.Fatalf("no reset yet: %v %v", at, err)
	}
	first := time.Date(2026, 11, 24, 10, 0, 0, 0, time.UTC)
	reset, err := repo.ResetAnalytics(ctx, "r1", false, first)
	if err != nil || reset.Deleted["run_cluster_maps"] != 1 || reset.Deleted["topics"] != 1 || reset.Deleted["trends"] != 1 || reset.Deleted["topic_assignments"] != 1 || reset.Deleted["manual_actions"] != 1 ||
		reset.Deleted["topic_analyses"] != 1 || reset.Deleted["trend_analyses"] != 1 {
		t.Fatalf("live reset = %+v %v", reset, err)
	}
	for collection, left := range map[string]string{"topics": "t-series", "trends": "tr-series"} {
		if count(t, database, collection, bson.M{}) != 1 || count(t, database, collection, bson.M{"_id": left}) != 1 {
			t.Fatalf("%s: series data must stay", collection)
		}
	}
	if count(t, database, "run_cluster_maps", bson.M{"run_id": "series-run"}) != 1 || count(t, database, "run_documents", bson.M{"run_id": "series-run"}) != 1 || count(t, database, "topic_analyses", bson.M{"run_id": "series-run"}) != 1 || count(t, database, "trend_analyses", bson.M{"run_id": "series-run"}) != 1 || count(t, database, "keyword_proposals", bson.M{}) != 1 || count(t, database, "manual_actions", bson.M{}) != 1 {
		t.Fatal("series rows must stay")
	}
	second := first.Add(time.Hour)
	if _, err := repo.ResetAnalytics(ctx, "r2", true, second); err != nil {
		t.Fatal(err)
	}
	for _, collection := range []string{"run_cluster_maps", "topics", "trends", "topic_assignments", "topic_analyses", "trend_analyses", "run_documents", "keyword_proposals", "manual_actions"} {
		if n := count(t, database, collection, bson.M{}); n != 0 {
			t.Fatalf("%s left %d after a full reset", collection, n)
		}
	}
	if count(t, database, "pipeline_runs", bson.M{}) != 2 || count(t, database, "item_documents", bson.M{}) != 1 || count(t, database, "document_embeddings", bson.M{}) != 1 {
		t.Fatal("runs, documents and embeddings must stay")
	}
	if at, err := repo.LatestResetAt(ctx); err != nil || at == nil || !at.Equal(second) {
		t.Fatalf("latest reset = %v %v", at, err)
	}
	if resets, err := repo.ListResets(ctx, 10); err != nil || len(resets) != 2 || resets[0].ID != "r2" || !resets[0].IncludeBacktests || resets[1].ID != "r1" {
		t.Fatalf("reset history = %+v %v", resets, err)
	}
}

// TestReclusterWindowAgainstMongo measures the window, documents and missing vectors of the newest version.
func TestReclusterWindowAgainstMongo(t *testing.T) {
	ctx := context.Background()
	database := devToolsDatabase(t)
	newest := time.Date(2026, 11, 10, 4, 0, 0, 0, time.UTC)
	insert(t, database, "item_documents",
		bson.M{"_id": "a", "preprocessing_version": "v2", "published_at": newest.Add(-72 * time.Hour)},
		bson.M{"_id": "b", "preprocessing_version": "v2", "published_at": newest},
		bson.M{"_id": "c", "preprocessing_version": "v2", "published_at": newest.Add(-24 * time.Hour)},
		bson.M{"_id": "old", "preprocessing_version": "v2", "published_at": time.Date(2010, 7, 10, 0, 0, 0, 0, time.UTC)},
		bson.M{"_id": "undated", "preprocessing_version": "v2", "published_at": nil},
		bson.M{"_id": "v1", "preprocessing_version": "v1", "published_at": newest.Add(-200 * time.Hour)})
	insert(t, database, "document_embeddings", bson.M{"_id": "a:k", "document_id": "a"}, bson.M{"_id": "b:k", "document_id": "b"})
	repo, err := NewDevToolsRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	preview, err := repo.ReclusterWindow(ctx, nil, newest.Add(24*time.Hour))
	if err != nil || preview.PreprocessingVersion != "v2" || !preview.EvaluatedAt.Equal(newest) || preview.WindowHours != 73 || preview.Documents != 3 || preview.MissingVectors != 1 {
		t.Fatalf("preview = %+v %v", preview, err)
	}
	at := newest.Add(-12 * time.Hour)
	preview, err = repo.ReclusterWindow(ctx, &at, newest)
	if err != nil || preview.WindowHours != 61 || preview.Documents != 2 || preview.MissingVectors != 1 {
		t.Fatalf("preview at T = %+v %v", preview, err)
	}
	if preview.StoredVersions["v2"] != 5 || preview.StoredVersions["v1"] != 1 {
		t.Fatalf("stored versions = %v", preview.StoredVersions)
	}

	// Once a run records the version the Processor selects, the preview counts that version only: before a
	// REPROCESS builds it, nothing is in the window even though v2 documents exist.
	insert(t, database, "pipeline_runs", bson.M{"_id": "r-old", "requested_at": newest.Add(-time.Hour), "preprocessing_version": "v2"},
		bson.M{"_id": "r-new", "requested_at": newest, "preprocessing_version": "v3"}, bson.M{"_id": "r-none", "requested_at": newest.Add(time.Hour)})
	preview, err = repo.ReclusterWindow(ctx, nil, newest.Add(24*time.Hour))
	if err != nil || preview.PreprocessingVersion != "v3" || preview.WindowHours != 0 || preview.Documents != 0 || preview.StoredVersions["v2"] != 5 {
		t.Fatalf("preview with a v3 processor = %+v %v", preview, err)
	}
}
