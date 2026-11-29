package app

import (
	"context"
	"fmt"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
)

// TestAppKeywordFlow exercises production HTTP/module/service/Mongo wiring.
func TestAppKeywordFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	application, err := New(config.Config{
		Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff},
		Scrapers:  config.DefaultScraperConfig(),
		Processor: config.DefaultProcessorConfig(),
		HTTP:      config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second},
		MongoDB:   config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_keyword_http_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5},
	}, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := application.mongoDB.Database().Drop(ctx); err != nil {
			t.Error(err)
		}
		if err := application.mongoDB.Disconnect(ctx); err != nil {
			t.Error(err)
		}
	})
	if err := scrapermongo.EnsureKeywordIndexes(context.Background(), application.mongoDB.Database()); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	t.Cleanup(server.Close)
	path := "/api/v1/admin/scrapers/threads/keywords"
	created, location := appSeedRequest(t, server, "POST", path, `{"query":"  BIGBANG   TOUR ","is_active":true}`, 201)
	keyword := created["data"].(map[string]any)
	id := keyword["id"].(string)
	if keyword["query"] != "bigbang tour" || keyword["origin"].(map[string]any)["type"] != "USER" || keyword["origin"].(map[string]any)["topic_id"] != nil || location != path+"/"+id {
		t.Fatalf("bad creation: %#v %s", keyword, location)
	}
	duplicate, _ := appSeedRequest(t, server, "POST", path, `{"query":"bigbang tour","is_active":false}`, 409)
	if duplicate["error"].(map[string]any)["code"] != "DUPLICATE_KEYWORD" {
		t.Fatalf("duplicate not enforced: %#v", duplicate)
	}
	appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/tiktok/keywords", `{"query":"BIGBANG TOUR","is_active":true}`, 201)
	listed, _ := appSeedRequest(t, server, "GET", path+"?filter[origin]=USER&filter[is_active]=true&page[size]=1", "", 200)
	items := listed["data"].([]any)
	if len(items) != 1 || items[0].(map[string]any)["created_at"] != keyword["created_at"] || listed["meta"].(map[string]any)["page"].(map[string]any)["total_items"] != float64(1) {
		t.Fatalf("persisted page mismatch: %#v", listed)
	}
	updated, _ := appSeedRequest(t, server, "PUT", location, `{"query":" New   Query ","is_active":false}`, 200)
	data := updated["data"].(map[string]any)
	if data["id"] != id || data["source"] != "threads" || data["created_at"] != keyword["created_at"] || data["query"] != "new query" || data["is_active"] != false || data["origin"].(map[string]any)["type"] != "USER" {
		t.Fatalf("immutable data changed: %#v", data)
	}
	appSeedRequest(t, server, "PUT", "/api/v1/admin/scrapers/tiktok/keywords/"+id, `{"query":"x","is_active":true}`, 404)
	listed, _ = appSeedRequest(t, server, "GET", path+"?filter[is_active]=true", "", 200)
	if len(listed["data"].([]any)) != 0 {
		t.Fatal("inactive keyword included")
	}
	for _, method := range []string{"GET", "POST", "PUT"} {
		newsPath := "/api/v1/admin/scrapers/news/keywords"
		if method == "PUT" {
			newsPath += "/" + id
		}
		payload, _ := appSeedRequest(t, server, method, newsPath, "", 422)
		if payload["error"].(map[string]any)["code"] != "SOURCE_CAPABILITY_UNSUPPORTED" {
			t.Fatal("News capability was not checked")
		}
	}
	// A stored Topic keyword models future Processor output without adding its API.
	topicID := "019a0000-0000-7000-8000-000000000099"
	topicKeyword := model.ScraperKeyword{ID: "019a0000-0000-7000-8000-000000000098", Source: model.SourceThreads, Query: "topic query", Origin: model.KeywordOrigin{Type: model.KeywordOriginTopic, TopicID: &topicID}, IsActive: true, CreatedAt: time.Now().UTC().Truncate(time.Millisecond), UpdatedAt: time.Now().UTC().Truncate(time.Millisecond)}
	if _, err := application.mongoDB.Database().Collection("scraper_keywords").InsertOne(context.Background(), topicKeyword); err != nil {
		t.Fatal(err)
	}
	updated, _ = appSeedRequest(t, server, "PUT", path+"/"+topicKeyword.ID, `{"query":" TOPIC updated ","is_active":false}`, 200)
	origin := updated["data"].(map[string]any)["origin"].(map[string]any)
	if origin["type"] != "TOPIC" || origin["topic_id"] != topicID {
		t.Fatalf("Topic provenance changed: %#v", origin)
	}
	listed, _ = appSeedRequest(t, server, "GET", path+"?filter[origin]=TOPIC", "", 200)
	if len(listed["data"].([]any)) != 1 {
		t.Fatal("Topic filter failed")
	}
}
