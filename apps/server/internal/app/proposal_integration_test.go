package app

import (
	"context"
	"fmt"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestAppKeywordProposalFlow approves and rejects proposals shaped like the Processor writes them.
func TestAppKeywordProposalFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	application, err := New(config.Config{
		Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff},
		Scrapers:  config.DefaultScraperConfig(),
		Processor: config.DefaultProcessorConfig(),
		HTTP:      config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second},
		MongoDB:   config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_proposal_http_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5},
	}, testLogger())
	if err != nil {
		t.Fatal(err)
	}
	database := application.mongoDB.Database()
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := database.Drop(ctx); err != nil {
			t.Error(err)
		}
		if err := application.mongoDB.Disconnect(ctx); err != nil {
			t.Error(err)
		}
	})
	ctx := context.Background()
	if err := scrapermongo.EnsureKeywordIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	created := time.Date(2026, 11, 15, 7, 0, 0, 0, time.UTC)
	// Python writes `revision: 0` as a 32-bit integer; the server must decode and match it.
	proposals := []any{
		bson.M{"_id": "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10", "topic_id": "topic-storm", "query": "bão yagi", "status": "PENDING",
			"topic_name": "Bão Yagi đổ bộ", "coherence": "COHERENT", "created_by_run_id": "run-1", "created_at": created, "revision": int32(0)},
		bson.M{"_id": "6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a11", "topic_id": "topic-gold", "query": "giá vàng hôm nay", "status": "PENDING",
			"topic_name": "Giá vàng", "coherence": "COHERENT", "created_by_run_id": "run-1", "created_at": created.Add(time.Minute), "revision": int32(0)},
	}
	if _, err := database.Collection("keyword_proposals").InsertMany(ctx, proposals); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	t.Cleanup(server.Close)

	// TikTok already crawls the storm query; approval links it instead of failing.
	existing, _ := appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/tiktok/keywords", `{"query":"bão yagi","is_active":false}`, 201)
	existingID := existing["data"].(map[string]any)["id"].(string)

	listed, _ := appSeedRequest(t, server, "GET", "/api/v1/admin/keyword-proposals?filter[status]=PENDING&page[size]=1", "", 200)
	items := listed["data"].([]any)
	if len(items) != 1 || items[0].(map[string]any)["query"] != "giá vàng hôm nay" || listed["meta"].(map[string]any)["page"].(map[string]any)["total_items"] != float64(2) {
		t.Fatalf("pending list: %#v", listed)
	}

	base := "/api/v1/admin/keyword-proposals/6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a10"
	approved, _ := appSeedRequest(t, server, "POST", base+"/approve", `{"sources":["threads","tiktok"],"expected_revision":0}`, 200)
	data := approved["data"].(map[string]any)
	keywords := data["keywords"].([]any)
	if data["status"] != "APPROVED" || data["revision"] != float64(1) || data["decided_at"] == nil || len(keywords) != 2 {
		t.Fatalf("approval: %#v", data)
	}
	threads, tiktok := keywords[0].(map[string]any), keywords[1].(map[string]any)
	if threads["created"] != true || tiktok["created"] != false || tiktok["keyword_id"] != existingID {
		t.Fatalf("linked keywords: %#v", keywords)
	}
	threadKeywords, _ := appSeedRequest(t, server, "GET", "/api/v1/admin/scrapers/threads/keywords?filter[origin]=TOPIC&filter[is_active]=true", "", 200)
	keyword := threadKeywords["data"].([]any)[0].(map[string]any)
	if keyword["id"] != threads["keyword_id"] || keyword["query"] != "bão yagi" || keyword["origin"].(map[string]any)["topic_id"] != "topic-storm" {
		t.Fatalf("topic keyword: %#v", keyword)
	}

	// The same approval is replayable; any other decision on a decided proposal conflicts.
	appSeedRequest(t, server, "POST", base+"/approve", `{"sources":["threads","tiktok"],"expected_revision":0}`, 200)
	conflict, _ := appSeedRequest(t, server, "POST", base+"/reject", `{"expected_revision":1}`, 409)
	if conflict["error"].(map[string]any)["code"] != "KEYWORD_PROPOSAL_CONFLICT" {
		t.Fatalf("conflict code: %#v", conflict)
	}

	gold := "/api/v1/admin/keyword-proposals/6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a11"
	appSeedRequest(t, server, "POST", gold+"/reject", `{"expected_revision":3}`, 409)
	rejected, _ := appSeedRequest(t, server, "POST", gold+"/reject", `{"expected_revision":0}`, 200)
	if rejected["data"].(map[string]any)["status"] != "REJECTED" {
		t.Fatalf("rejection: %#v", rejected)
	}
	appSeedRequest(t, server, "POST", "/api/v1/admin/keyword-proposals/6f1c2c43-5d0e-5b7e-9a51-0e5d4f3b2a12/reject", `{"expected_revision":0}`, 404)
	appSeedRequest(t, server, "POST", "/api/v1/admin/keyword-proposals/nope/approve", `{"sources":["threads"],"expected_revision":0}`, 400)
	appSeedRequest(t, server, "POST", gold+"/approve", `{"sources":["news"],"expected_revision":1}`, 422)

	for status, total := range map[string]float64{"PENDING": 0, "APPROVED": 1, "REJECTED": 1} {
		page, _ := appSeedRequest(t, server, "GET", "/api/v1/admin/keyword-proposals?filter[status]="+status, "", 200)
		if page["meta"].(map[string]any)["page"].(map[string]any)["total_items"] != total {
			t.Errorf("%s total: %#v", status, page["meta"])
		}
	}
}
