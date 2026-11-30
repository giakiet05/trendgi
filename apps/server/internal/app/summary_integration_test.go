package app

import (
	"context"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestAppSummaryFlow covers real MongoDB mapping, missing configs, and HTTP probes.
func TestAppSummaryFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	private := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/readyz" {
			t.Error("wrong readiness path")
		}
		w.Header().Set("Content-Type", "application/json")
		if _, err := w.Write([]byte(`{"status":"ready"}`)); err != nil {
			t.Error(err)
		}
	}))
	defer private.Close()
	scrapers := config.DefaultScraperConfig()
	scrapers.ThreadsURL = private.URL
	scrapers.TikTokURL = private.URL
	scrapers.YouTubeURL = private.URL
	scrapers.NewsURL = private.URL
	scrapers.FacebookURL = private.URL
	application, err := New(config.Config{Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff}, HTTP: config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second}, MongoDB: config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_summary_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5}, Scrapers: scrapers, Processor: config.DefaultProcessorConfig()}, testLogger())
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
	if _, err := application.mongoDB.Database().Collection("scraper_configs").InsertOne(context.Background(), model.ScraperConfig{Source: model.SourceNews, IsEnabled: true, Revision: 2}); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	defer server.Close()
	data, _ := appRunRequest(t, server, "GET", "/api/v1/admin/scrapers", "", "", 200)
	items := data["data"].([]any)
	if len(items) != 5 {
		t.Fatalf("missing source entries: %#v", items)
	}
	first := items[0].(map[string]any)
	last := items[3].(map[string]any)
	if first["is_configured"] != false || first["is_enabled"] != nil || first["schedule"] != nil || first["revision"] != nil || first["last_run"] != nil || first["service_status"] != "READY" {
		t.Fatalf("missing-config contract: %#v", first)
	}
	if last["is_configured"] != true || last["is_enabled"] != true || last["revision"] != float64(2) {
		t.Fatalf("config projection: %#v", last)
	}
	appRunRequest(t, server, "GET", "/api/v1/admin/scrapers?unknown=x", "", "", 400)
	appRunRequest(t, server, "GET", "/api/v1/admin/scrapers", "", "{}", 400)
}
