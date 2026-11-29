package app

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scrapermongo "github.com/giakiet05/thesis/apps/server/internal/scraper/mongo"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestAppControlFlow verifies public routing, Mongo intent persistence and private HTTP.
func TestAppControlFlow(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	now := time.Now().UTC()
	commandID, pollID := "019a0000-0000-7000-8000-000000000001", "019a0000-0000-7000-8000-000000000002"
	snapshot := model.PollSnapshot{PollID: pollID, CommandID: commandID, Source: model.SourceThreads, State: model.RunRunning, AcceptedAt: now, StartedAt: &now, SnapshotRevision: 2}
	var lock sync.Mutex
	missing := false
	private := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		lock.Lock()
		defer lock.Unlock()
		if missing {
			w.WriteHeader(404)
			if err := json.NewEncoder(w).Encode(map[string]any{"detail": map[string]string{"code": "POLL_NOT_FOUND"}}); err != nil {
				t.Error(err)
			}
			return
		}
		if r.Method == "PUT" {
			var intent struct {
				Action   string `json:"action"`
				Revision int64  `json:"control_revision"`
			}
			if err := json.NewDecoder(r.Body).Decode(&intent); err != nil {
				t.Error(err)
			}
			snapshot.ControlRevision = intent.Revision
			snapshot.SnapshotRevision++
			switch intent.Action {
			case "pause":
				snapshot.State = model.RunPaused
			case "resume":
				snapshot.State = model.RunRunning
			case "cancel":
				snapshot.State = model.RunCancelled
				snapshot.FinishedAt = &now
				snapshot.Progress = &model.PollProgress{ItemsPublished: 9}
			default:
				t.Errorf("unexpected action %q", intent.Action)
			}
		}
		if r.Method == "POST" {
			w.WriteHeader(202)
		}
		if err := json.NewEncoder(w).Encode(snapshot); err != nil {
			t.Error(err)
		}
	}))
	defer private.Close()
	scrapers := config.DefaultScraperConfig()
	scrapers.ThreadsURL = private.URL
	application, err := New(config.Config{Environment: config.EnvironmentTest, Auth: config.AuthConfig{Mode: config.AuthModeOff}, HTTP: config.HTTPConfig{ReadinessTimeout: time.Second, ShutdownTimeout: time.Second}, MongoDB: config.MongoDBConfig{URI: uri, Database: fmt.Sprintf("trend_control_http_test_%d", time.Now().UnixNano()), ConnectTimeout: time.Second, OperationTimeout: 5 * time.Second, MaxPoolSize: 5}, Scrapers: scrapers, Processor: config.DefaultProcessorConfig()}, testLogger())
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
	if err := scrapermongo.EnsureRunIndexes(context.Background(), db); err != nil {
		t.Fatal(err)
	}
	if _, err := db.Collection("scraper_configs").InsertOne(context.Background(), model.ScraperConfig{Source: model.SourceThreads, IsEnabled: true, Revision: 1}); err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(application.server.Handler)
	defer server.Close()
	appSeedRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/seed-channels", `{"target_key":"example","display_name":"Example","is_active":true,"channel_config":null}`, 201)
	response, _ := appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/runs", commandID, "", 202)
	id := response["data"].(map[string]any)["id"].(string)
	control := func(action, body string, status int) map[string]any {
		t.Helper()
		request, err := http.NewRequest("POST", server.URL+"/api/v1/admin/scrapers/runs/"+id+"/"+action, strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		request.Header.Set("Content-Type", "application/json")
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
			t.Fatalf("control %s: %d %#v", action, response.StatusCode, result)
		}
		return result
	}
	// No body and no Content-Type (a bare curl -X POST) is a client error, not a 500.
	bare, err := http.NewRequest("POST", server.URL+"/api/v1/admin/scrapers/runs/"+id+"/cancel", nil)
	if err != nil {
		t.Fatal(err)
	}
	bareResponse, err := server.Client().Do(bare)
	if err != nil {
		t.Fatal(err)
	}
	bareResponse.Body.Close()
	if bareResponse.StatusCode != http.StatusUnsupportedMediaType {
		t.Fatalf("bare control request: %d", bareResponse.StatusCode)
	}
	control("pause", `{}`, 422)
	control("pause", `{"expected_control_revision":null}`, 422)
	control("pause", `{"expected_control_revision":-1}`, 422)
	control("pause", `{"expected_control_revision":0,"extra":true}`, 422)
	result := control("pause", `{"expected_control_revision":0}`, 202)["data"].(map[string]any)
	if result["status"] != "PAUSED" || result["control_revision"] != float64(1) {
		t.Fatal(result)
	}
	appRunRequest(t, server, "POST", "/api/v1/admin/scrapers/threads/runs", "019a0000-0000-7000-8000-000000000003", "", 409)
	if _, err := db.Collection("scraper_configs").UpdateByID(context.Background(), model.SourceThreads, bson.M{"$set": bson.M{"is_enabled": false}}); err != nil {
		t.Fatal(err)
	}
	control("pause", `{"expected_control_revision":0}`, 202)
	control("resume", `{"expected_control_revision":0}`, 409)
	result = control("resume", `{"expected_control_revision":1}`, 202)["data"].(map[string]any)
	if result["status"] != "RUNNING" {
		t.Fatal(result)
	}
	result = control("cancel", `{"expected_control_revision":2}`, 202)["data"].(map[string]any)
	if result["status"] != "CANCELLED" || result["counts"].(map[string]any)["items_published"] != float64(9) {
		t.Fatal(result)
	}
	control("resume", `{"expected_control_revision":3}`, 409)
	// Simulate a retained paused execution whose scraper process has disappeared.
	if _, err := db.Collection("scraper_runs").UpdateByID(context.Background(), id, bson.M{"$set": bson.M{"status": model.RunPaused, "finished_at": nil}}); err != nil {
		t.Fatal(err)
	}
	lock.Lock()
	missing = true
	lock.Unlock()
	result, _ = appRunRequest(t, server, "GET", "/api/v1/admin/scrapers/runs/"+id, "", "", 200)
	if result["data"].(map[string]any)["status"] != "UNKNOWN" {
		t.Fatal(result)
	}
}
