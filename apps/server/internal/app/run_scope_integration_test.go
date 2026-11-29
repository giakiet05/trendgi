package app

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"sync/atomic"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
)

// TestAppScopedRunFlow verifies route selection, durable scope, and failed partial results.
func TestAppScopedRunFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	var expectedKinds atomic.Value
	expectedKinds.Store([]string{})
	private := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Run creation first asks for the scraper's runtime defaults; without them the server records the
		// config overrides alone, which is all this test needs.
		if r.Method != http.MethodPost {
			http.NotFound(w, r)
			return
		}
		kinds := expectedKinds.Load().([]string)
		var command struct {
			CommandID string `json:"command_id"`
			Targets   []struct {
				Kind string `json:"kind"`
			} `json:"targets"`
		}
		if err := json.NewDecoder(r.Body).Decode(&command); err != nil {
			t.Error(err)
		}
		if len(command.Targets) != len(kinds) {
			t.Errorf("wrong target count: %#v", command.Targets)
		}
		for i, target := range command.Targets {
			if i >= len(kinds) || target.Kind != kinds[i] {
				t.Errorf("wrong target group: %#v", command.Targets)
			}
		}
		now := time.Now().UTC()
		w.WriteHeader(http.StatusAccepted)
		if err := json.NewEncoder(w).Encode(model.PollSnapshot{
			PollID: command.CommandID, CommandID: command.CommandID, Source: model.SourceThreads,
			State: model.RunFailed, AcceptedAt: now, StartedAt: &now, FinishedAt: &now,
			Result: &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: int64(len(command.Targets)), TargetsFailed: 1, ItemsPublished: 4}},
			Error:  &model.RunError{Code: "POLL_TIMEOUT", Message: "Poll timed out."},
		}); err != nil {
			t.Error(err)
		}
	}))
	defer private.Close()
	scrapers := config.DefaultScraperConfig()
	scrapers.ThreadsURL = private.URL
	application, err := New(config.Config{Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff}, HTTP: config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second}, MongoDB: config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_scope_http_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5}, Scrapers: scrapers, Processor: config.DefaultProcessorConfig()}, testLogger())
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
	db := application.mongoDB.Database()
	ctx := context.Background()
	if err := scrapermongo.EnsureRunIndexes(ctx, db); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Collection("scraper_configs").InsertOne(ctx, model.ScraperConfig{Source: model.SourceThreads, IsEnabled: true, Revision: 1}); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	defer server.Close()
	appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/seed-channels", `{"target_key":"example","display_name":"Example","is_active":true,"channel_config":null}`, 201)
	appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/keywords", `{"query":"trend","is_active":true}`, 201)
	for i, test := range []struct {
		path  string
		scope model.RunTargetScope
		kinds []string
	}{
		{"", model.RunTargetsAll, []string{"SEED", "KEYWORD"}},
		{"/seeds", model.RunTargetsSeeds, []string{"SEED"}},
		{"/keywords", model.RunTargetsKeywords, []string{"KEYWORD"}},
	} {
		expectedKinds.Store(test.kinds)
		key := fmt.Sprintf("019a0000-0000-7000-8000-%012d", i+100)
		path := "/api/v1/admin/scrapers/threads/runs" + test.path
		data, location := appRunRequest(t, server, "POST", path, key, "", 202)
		run := data["data"].(map[string]any)
		if run["target_scope"] != string(test.scope) || run["status"] != "FAILED" || run["health_status"] != "DEGRADED" || run["counts"].(map[string]any)["items_published"] != float64(4) {
			t.Fatalf("lost scoped partial result: %#v", run)
		}
		appRunRequest(t, server, "POST", path, key, "", 200)
		detail, _ := appRunRequest(t, server, "GET", location, "", "", 200)
		if detail["data"].(map[string]any)["target_scope"] != string(test.scope) {
			t.Fatal("scope not persisted")
		}
		other := "/api/v1/admin/scrapers/threads/runs"
		if test.scope == model.RunTargetsAll {
			other += "/seeds"
		}
		appRunRequest(t, server, "POST", other, key, "", 409)
		appRunRequest(t, server, "POST", path, key, "{}", 400)
		appRunRequest(t, server, "POST", path, "", "", 400)
	}
	appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/news/runs/keywords", "019a0000-0000-7000-8000-000000000200", "", 422)
}
