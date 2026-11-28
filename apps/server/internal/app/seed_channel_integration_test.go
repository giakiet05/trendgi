package app

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
)

// TestAppSeedChannelFlow verifies production wiring through HTTP and real MongoDB.
func TestAppSeedChannelFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	application, err := New(config.Config{
		Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff},
		Scrapers:  config.DefaultScraperConfig(),
		Processor: config.DefaultProcessorConfig(),
		HTTP:      config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second},
		MongoDB: config.MongoDBConfig{
			URI: uri, Database: fmt.Sprintf("trend_seed_http_test_%d", time.Now().UnixNano()),
			ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5,
		},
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
	if err := scrapermongo.EnsureSeedChannelIndexes(context.Background(), application.mongoDB.Database()); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	t.Cleanup(server.Close)
	body := `{"target_key":" @Creator ","display_name":"Creator","is_active":true,"channel_config":null}`
	created, location := appSeedRequest(t, server, http.MethodPost, "/api/v1/admin/scrapers/threads/seed-channels", body, 201)
	seed := created["data"].(map[string]any)
	id := seed["id"].(string)
	if seed["target_key"] != "creator" || location != "/api/v1/admin/scrapers/threads/seed-channels/"+id {
		t.Fatalf("unexpected create response: %#v %s", seed, location)
	}
	duplicate, _ := appSeedRequest(t, server, http.MethodPost, "/api/v1/admin/scrapers/threads/seed-channels", body, 409)
	if duplicate["error"].(map[string]any)["code"] != "DUPLICATE_SEED_CHANNEL" {
		t.Fatalf("duplicate index not enforced: %#v", duplicate)
	}
	listed, _ := appSeedRequest(t, server, http.MethodGet, "/api/v1/admin/scrapers/threads/seed-channels?filter[is_active]=true&page[size]=1", "", 200)
	if len(listed["data"].([]any)) != 1 || listed["meta"].(map[string]any)["page"].(map[string]any)["total_items"] != float64(1) {
		t.Fatalf("unexpected persisted list: %#v", listed)
	}
	updatedBody := `{"target_key":"creator","display_name":"Updated","is_active":false,"channel_config":null}`
	updated, _ := appSeedRequest(t, server, http.MethodPut, location, updatedBody, 200)
	data := updated["data"].(map[string]any)
	if data["id"] != id || data["source"] != "threads" || data["created_at"] != seed["created_at"] || data["is_active"] != false || data["display_name"] != "Updated" {
		t.Fatalf("bad persisted replacement: %#v", data)
	}
	appSeedRequest(t, server, http.MethodPut, "/api/v1/admin/scrapers/tiktok/seed-channels/"+id, updatedBody, 404)
	listed, _ = appSeedRequest(t, server, http.MethodGet, "/api/v1/admin/scrapers/threads/seed-channels?filter[is_active]=true", "", 200)
	if len(listed["data"].([]any)) != 0 {
		t.Fatalf("inactive seed included in active list: %#v", listed)
	}
	appSeedRequest(t, server, http.MethodGet, "/readyz", "", 200)
}

// appSeedRequest sends a real HTTP request and checks the expected JSON status.
func appSeedRequest(t *testing.T, server *httptest.Server, method, path, body string, status int) (map[string]any, string) {
	t.Helper()
	request, err := http.NewRequest(method, server.URL+path, strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if body != "" {
		request.Header.Set("Content-Type", "application/json")
	}
	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer func() {
		if err := response.Body.Close(); err != nil {
			t.Error(err)
		}
	}()
	data, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != status {
		t.Fatalf("%s %s expected %d, got %d: %s", method, path, status, response.StatusCode, data)
	}
	var payload map[string]any
	if err := json.Unmarshal(data, &payload); err != nil {
		t.Fatal(err)
	}
	return payload, response.Header.Get("Location")
}
