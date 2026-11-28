package app

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestAppRunFlow exercises public HTTP, services, real MongoDB, and private HTTP.
// The scraper endpoint is simulated; real Kafka publishing is a separate check.
func TestAppRunFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	commandID := "019a0000-0000-7000-8000-000000000001"
	pollID := "019a0000-0000-7000-8000-000000000002"
	var phase atomic.Int32
	var submissions atomic.Int32
	private := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			submissions.Add(1)
			var command struct {
				CommandID string           `json:"command_id"`
				Targets   []map[string]any `json:"targets"`
			}
			if err := json.NewDecoder(r.Body).Decode(&command); err != nil {
				t.Error(err)
			}
			if command.CommandID != commandID || len(command.Targets) != 2 || command.Targets[0]["kind"] != "SEED" || command.Targets[1]["query"] != "bigbang" {
				t.Errorf("incomplete private command: %#v", command)
			}
			w.WriteHeader(202)
		} else if phase.Load() == 2 {
			w.WriteHeader(404)
			if _, err := w.Write([]byte(`{"detail":{"code":"POLL_NOT_FOUND"}}`)); err != nil {
				t.Error(err)
			}
			return
		}
		now := time.Now().UTC()
		snapshot := model.PollSnapshot{PollID: pollID, CommandID: commandID, Source: model.SourceThreads, State: model.RunRunning, AcceptedAt: now, StartedAt: &now}
		if phase.Load() == 1 {
			snapshot.State = model.RunCompleted
			snapshot.FinishedAt = &now
			snapshot.Result = &model.PollResult{HealthStatus: "DEGRADED", RunCounts: model.RunCounts{TargetsRequested: 2, TargetsFailed: 1, ItemsPublished: 4}}
		}
		if err := json.NewEncoder(w).Encode(snapshot); err != nil {
			t.Error(err)
		}
	}))
	defer private.Close()
	scrapers := config.DefaultScraperConfig()
	scrapers.ThreadsURL = private.URL
	scrapers.PollInterval = 10 * time.Millisecond
	application, err := New(config.Config{Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff}, HTTP: config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second}, MongoDB: config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_run_http_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5}, Scrapers: scrapers, Processor: config.DefaultProcessorConfig()}, testLogger())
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
	appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/keywords", `{"query":"BIGBANG","is_active":true}`, 201)
	data, location := appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/runs", commandID, "", 202)
	run := data["data"].(map[string]any)
	id := run["id"].(string)
	if run["status"] != "RUNNING" || location != "/api/v1/admin/scrapers/runs/"+id || run["input"] != nil {
		t.Fatalf("unexpected run: %#v %s", run, location)
	}
	appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/runs", "019a0000-0000-7000-8000-000000000003", "", 409)
	appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/tiktok/runs", commandID, "", 409)
	// Replay must succeed even after disabling config and changing active targets.
	if _, err := db.Collection("scraper_configs").UpdateByID(ctx, model.SourceThreads, bson.M{"$set": bson.M{"is_enabled": false}}); err != nil {
		t.Fatal(err)
	}
	appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/runs", commandID, "", 200)
	if submissions.Load() != 1 {
		t.Fatal("replay dispatched a second command")
	}
	phase.Store(1)
	// The lifecycle tracker updates MongoDB even when clients do not poll detail.
	trackerCtx, cancel := context.WithCancel(ctx)
	done := make(chan struct{})
	go func() { defer close(done); application.scrapers.Run(trackerCtx) }()
	defer func() { cancel(); <-done }()
	deadline := time.Now().Add(3 * time.Second)
	for {
		var saved model.ScraperRun
		if err := db.Collection("scraper_runs").FindOne(ctx, bson.M{"_id": id}).Decode(&saved); err != nil {
			t.Fatal(err)
		}
		if saved.Status == model.RunCompleted {
			break
		}
		if time.Now().After(deadline) {
			t.Fatal("tracker did not persist completion")
		}
		time.Sleep(10 * time.Millisecond)
	}
	detail, _ := appRunRequest(t, server, "GET", location, "", "", 200)
	final := detail["data"].(map[string]any)
	if final["status"] != "COMPLETED" || final["health_status"] != "DEGRADED" || final["counts"].(map[string]any)["items_published"] != float64(4) {
		t.Fatalf("final metadata: %#v", final)
	}
	listed, _ := appRunRequest(t, server, "GET", "/api/v1/admin/scrapers/runs?filter[source]=threads&filter[status]=COMPLETED&page[size]=1", "", "", 200)
	if len(listed["data"].([]any)) != 1 {
		t.Fatal("run list missing completed record")
	}
	for _, test := range []struct {
		method, path, key, body string
		status                  int
	}{
		{"POST", "/api/v1/admin/scrapers/threads/runs", "", "", 400},
		{"POST", "/api/v1/admin/scrapers/threads/runs", "bad", "", 400},
		{"POST", "/api/v1/admin/scrapers/threads/runs", commandID, "{}", 400},
		{"POST", "/api/v1/admin/scrapers/unknown/runs", commandID, "", 404},
		{"GET", "/api/v1/admin/scrapers/runs/bad", "", "", 400},
		{"GET", "/api/v1/admin/scrapers/runs/019a0000-0000-7000-8000-000000000099", "", "", 404},
		{"GET", "/api/v1/admin/scrapers/runs?unknown=x", "", "", 400},
		{"GET", location, "", "{}", 400},
	} {
		appRunRequest(t, server, test.method, test.path, test.key, test.body, test.status)
	}
}

// appRunRequest executes a request with its idempotency header and decodes JSON.
func appRunRequest(t *testing.T, server *httptest.Server, method, path, key, body string, status int) (map[string]any, string) {
	t.Helper()
	request, err := http.NewRequest(method, server.URL+path, strings.NewReader(body))
	if err != nil {
		t.Fatal(err)
	}
	if key != "" {
		request.Header.Set("Idempotency-Key", key)
	}
	response, err := server.Client().Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	var result map[string]any
	if err := json.NewDecoder(response.Body).Decode(&result); err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != status {
		t.Fatalf("%s %s: wanted %d, got %d: %#v", method, path, status, response.StatusCode, result)
	}
	return result, response.Header.Get("Location")
}
