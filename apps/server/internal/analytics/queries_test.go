package analytics

import (
	"context"
	"encoding/json"
	"fmt"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestListQueryValidation checks the UI limits and rejects ambiguous, unsupported or overflowing queries.
func TestListQueryValidation(t *testing.T) {
	for _, size := range []string{"10", "25", "50", "100"} {
		q, err := ParseListQuery(url.Values{"page[size]": {size}}, "topics")
		if err != nil || q.Size < 10 {
			t.Fatalf("size %s: %+v %v", size, q, err)
		}
	}
	for _, raw := range []string{"page[size]=20", "page[number]=0", "page[number]=9223372036854775807", "q=a&q=b", "wat=x", "sort=evil", "from=2026-99-01", "from=2026-12-02&to=2026-12-01", "source=unknown"} {
		values, err := url.ParseQuery(raw)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := ParseListQuery(values, "topics"); err == nil {
			t.Errorf("accepted %s", raw)
		}
	}
}

// queryDatabase provisions a uniquely named, disposable database and preserves all application data.
func queryDatabase(t *testing.T) *mongo.Database {
	t.Helper()
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required")
	}
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("v0912_queries_%d", time.Now().UnixNano()))
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Error(err)
		}
		if err := client.Disconnect(ctx); err != nil {
			t.Error(err)
		}
	})
	return database
}

// TestDatabasePaginationAndDetailIsolation traverses more than 300 matching topics with tied sort keys.
func TestDatabasePaginationAndDetailIsolation(t *testing.T) {
	database := queryDatabase(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 8, 0, 0, 0, 0, time.UTC)
	docs := []any{}
	for i := range 325 {
		docs = append(docs, bson.M{"_id": fmt.Sprintf("topic-%03d", i), "name": "same", "size": 12, "created_at": at, "last_seen_at": at, "sources": bson.M{"news": 12}, "analysis": bson.M{"scope": "EVENT", "name": "same", "summary": strings.Repeat("detail-only", 100), "key_points": bson.A{"private detail"}}, "keywords": bson.A{}})
	}
	docs = append(docs, bson.M{"_id": "other-namespace", "namespace": "series", "name": "secret", "size": 99, "analysis": bson.M{"scope": "EVENT"}}, bson.M{"_id": "hidden", "hidden": bson.M{"reason": "SPAM", "note": "review"}, "name": "hidden", "size": 1, "last_seen_at": at, "created_at": at, "analysis": bson.M{"scope": "EVENT"}}, bson.M{"_id": "flagged", "name": "flagged", "size": 1, "last_seen_at": at, "created_at": at, "analysis": bson.M{"scope": "EVENT", "flagged": true}})
	if _, err := database.Collection("topics").InsertMany(ctx, docs); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	for page := int64(1); page <= 4; page++ {
		result, err := repository.List(ctx, "topics", ListQuery{Number: page, Size: 100, Sort: "name"})
		if err != nil {
			t.Fatal(err)
		}
		if result.Page.TotalItems != 325 || result.Page.TotalPages != 4 || result.Counts["HIDDEN"] != 1 || result.Counts["NOISE"] != 1 {
			t.Fatalf("counts: %+v", result)
		}
		for _, row := range result.Items {
			if seen[row.ID] {
				t.Fatalf("duplicate %s", row.ID)
			}
			seen[row.ID] = true
		}
		encoded, err := json.Marshal(result.Items)
		if err != nil {
			t.Fatal(err)
		}
		for _, field := range []string{"summary", "observations", "evidence_ids", "representative_ids", "key_points", "story_events"} {
			if strings.Contains(string(encoded), `"`+field+`"`) {
				t.Fatalf("detail field %s leaked", field)
			}
		}
	}
	insights, err := repository.Insights(ctx, "")
	if err != nil {
		t.Fatal(err)
	}
	if insights.Counts["ACTIVE"] != 327 || insights.Posts != 3902 || len(insights.Topics) != 6 {
		t.Fatalf("global insights: %+v", insights)
	}
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	var explained bson.M
	if err := database.RunCommand(ctx, bson.D{{Key: "explain", Value: bson.D{{Key: "find", Value: "topic_observations"}, {Key: "filter", Value: bson.M{"topic_id": "topic-000"}}, {Key: "sort", Value: bson.D{{Key: "observed_at", Value: -1}, {Key: "_id", Value: -1}}}, {Key: "limit", Value: 1}, {Key: "collation", Value: bson.M{"locale": "vi", "strength": 2}}}}, {Key: "verbosity", Value: "queryPlanner"}}).Decode(&explained); err != nil {
		t.Fatal(err)
	}
	plan, err := json.Marshal(explained)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(plan), "api_topic_latest") {
		t.Fatalf("latest observation index unused: %s", plan)
	}
	if len(seen) != 325 {
		t.Fatalf("missing records: %d", len(seen))
	}
	empty, err := repository.List(ctx, "topics", ListQuery{Number: 99, Size: 25})
	if err != nil || len(empty.Items) != 0 || empty.Page.TotalItems != 325 {
		t.Fatalf("out of range: %+v %v", empty, err)
	}
	hidden, err := repository.List(ctx, "topics", ListQuery{Number: 1, Size: 10, Tab: "HIDDEN"})
	if err != nil || len(hidden.Items) != 1 || hidden.Items[0].Hidden.Reason != "SPAM" {
		t.Fatalf("hidden: %+v %v", hidden, err)
	}
	detail, err := repository.Detail(ctx, "topics", "topic-000", "")
	if err != nil || len(detail.Topics) != 1 || detail.Topics[0].ID != "topic-000" {
		t.Fatalf("direct detail: %+v %v", detail, err)
	}
	if _, err := repository.Detail(ctx, "topics", "other-namespace", ""); err != ErrTopicNotFound {
		t.Fatalf("namespace leak: %v", err)
	}
}

// TestTrendFiltersBeforePagination checks topic-domain joins, latest observations, nulls and calendar bounds.
func TestTrendFiltersBeforePagination(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Date(2026, 12, 7, 18, 0, 0, 0, time.UTC)
	if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic", "name": "gold", "analysis": bson.M{"scope": "EVENT", "domain": "ECONOMY"}}); err != nil {
		t.Fatal(err)
	}
	for i := range 15 {
		id := fmt.Sprintf("trend-%02d", i)
		if _, err := db.Collection("trends").InsertOne(ctx, bson.M{"_id": id, "topic_id": "topic", "title": "gold", "status": "RISING", "updated_at": at, "episode": bson.M{"items": 20, "sources": bson.M{"news": 20}}, "latest_score": bson.M{"score": float64(i)}, "analysis": bson.M{"risk": "LOW", "summary": "matching summary", "sentiment_choice": "POSITIVE", "sentiment": bson.M{"positive": 0.9, "neutral": 0.1, "negative": 0}}}); err != nil {
			t.Fatal(err)
		}
	}
	r, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	q := ListQuery{Number: 2, Size: 10, Domain: "ECONOMY", Source: "news", Risk: "LOW", Sentiment: "POSITIVE", Search: "matching", From: "2026-12-08", To: "2026-12-08"}
	result, err := r.List(ctx, "trends", q)
	if err != nil {
		t.Fatal(err)
	}
	if result.Page.TotalItems != 15 || len(result.Items) != 5 || result.Items[0].ID != "trend-04" {
		t.Fatalf("filtered page: %+v", result)
	}
	q.Risk = "HIGH"
	result, err = r.List(ctx, "trends", q)
	if err != nil || result.Page.TotalItems != 0 {
		t.Fatalf("risk filter: %+v %v", result, err)
	}
}

// TestLegacyPeakedStatusIsFilteredAsStable preserves the snapshot's compatibility mapping in both lists.
func TestLegacyPeakedStatusIsFilteredAsStable(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Now().UTC()
	if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic", "name": "topic", "size": 1, "last_seen_at": at, "analysis": bson.M{"scope": "EVENT"}}); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Collection("trends").InsertOne(ctx, bson.M{"_id": "legacy", "topic_id": "topic", "title": "legacy", "status": "PEAKED", "updated_at": at}); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	for _, collection := range []string{"topics", "trends"} {
		result, err := repository.List(ctx, collection, ListQuery{Number: 1, Size: 10, Status: "STABLE"})
		if err != nil || len(result.Items) != 1 || result.Items[0].Status != "STABLE" {
			t.Fatalf("%s: %+v %v", collection, result, err)
		}
	}
}

// TestOldEpisodeDetailRemainsReachable ensures the related-episode limit never hides the requested direct link.
func TestOldEpisodeDetailRemainsReachable(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Now().UTC()
	if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic", "name": "topic", "size": 1, "created_at": at, "last_seen_at": at}); err != nil {
		t.Fatal(err)
	}
	rows := make([]any, 60)
	for i := range rows {
		rows[i] = bson.M{"_id": fmt.Sprintf("episode-%02d", i), "topic_id": "topic", "status": "ENDED", "title": "episode", "created_at": at, "updated_at": at.Add(time.Duration(i) * time.Hour)}
	}
	if _, err := db.Collection("trends").InsertMany(ctx, rows); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(db)
	if err != nil {
		t.Fatal(err)
	}
	detail, err := repository.Detail(ctx, "trends", "episode-00", "")
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, trend := range detail.Trends {
		if trend.ID == "episode-00" {
			found = true
		}
	}
	if !found || len(detail.Trends) != 50 {
		t.Fatalf("old requested episode missing or unbounded: %d, found %v", len(detail.Trends), found)
	}
}
