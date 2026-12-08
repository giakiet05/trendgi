package analytics

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http/httptest"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/apicache"
	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestCachedHTTPListMutationAndDetail covers the controller/service/Redis/Mongo boundary and namespace guards.
func TestCachedHTTPListMutationAndDetail(t *testing.T) {
	db := queryDatabase(t)
	ctx := context.Background()
	at := time.Now().UTC()
	for _, id := range []string{"first", "second"} {
		if _, err := db.Collection("topics").InsertOne(ctx, bson.M{"_id": id, "name": id, "size": 5, "created_at": at, "last_seen_at": at, "analysis": bson.M{"scope": "EVENT"}, "sources": bson.M{}, "keywords": bson.A{}}); err != nil {
			t.Fatal(err)
		}
	}
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	var cacheStore apicache.Store
	if url := os.Getenv("REDIS_TEST_URL"); url != "" {
		parsed, err := urlpkgParse(url)
		if err != nil {
			t.Fatal(err)
		}
		store, err := apicache.Open(parsed)
		if err != nil {
			t.Fatal(err)
		}
		cacheStore = store
	} else {
		t.Skip("REDIS_TEST_URL is required")
	}
	cache := apicache.New(cacheStore, logger)
	cache.Invalidate()
	t.Cleanup(func() {
		if err := cache.Close(); err != nil {
			t.Error(err)
		}
	})
	handler, err := NewModule(db, logger, false)
	if err != nil {
		t.Fatal(err)
	}
	handler.ConfigureCache(cache, nil)
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/analytics")); err != nil {
		t.Fatal(err)
	}
	call := func(method, path, body string) *httptest.ResponseRecorder {
		t.Helper()
		w := httptest.NewRecorder()
		router.ServeHTTP(w, httptest.NewRequest(method, path, strings.NewReader(body)))
		return w
	}
	for _, path := range []string{"/analytics/topics?page[size]=10", "/analytics/topics/first", "/analytics/insights"} {
		for range 2 {
			w := call("GET", path, "")
			if w.Code != 200 {
				t.Fatalf("%s: %d %s", path, w.Code, w.Body.String())
			}
		}
	}
	w := call("PATCH", "/analytics/topics/first/category", `{"category":"GENERAL"}`)
	if w.Code != 200 {
		t.Fatalf("mutation: %s", w.Body.String())
	}
	w = call("GET", "/analytics/topics?page[size]=10", "")
	var result struct {
		Data []ListItem `json:"data"`
		Meta struct {
			Counts map[string]int64 `json:"counts"`
		} `json:"meta"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if len(result.Data) != 1 || result.Data[0].ID != "second" || result.Meta.Counts["GENERAL"] != 1 {
		t.Fatalf("stale page after mutation: %s", w.Body.String())
	}
	w = call("GET", "/analytics/topics/first", "")
	var detail struct {
		Data Snapshot `json:"data"`
	}
	if err := json.Unmarshal(w.Body.Bytes(), &detail); err != nil {
		t.Fatal(err)
	}
	if len(detail.Data.Topics) != 1 || detail.Data.Topics[0].CategoryOverride.Value != TopicCategoryGeneral {
		t.Fatalf("stale detail: %s", w.Body.String())
	}
	for _, tc := range []struct {
		path   string
		status int
	}{{"/analytics/topics?namespace=series", 403}, {"/analytics/topics/first?namespace=series", 403}, {"/analytics/insights?namespace=series", 403}, {"/analytics/topics?page[size]=999", 400}, {"/analytics/topics/missing", 404}, {"/analytics/topics?unknown=x", 400}} {
		if w := call("GET", tc.path, ""); w.Code != tc.status {
			t.Errorf("%s: got %d want %d", tc.path, w.Code, tc.status)
		}
	}
}

// urlpkgParse selects a separate disposable Redis database for analytics integration tests.
func urlpkgParse(raw string) (string, error) {
	parsed, err := url.Parse(raw)
	if err != nil {
		return "", err
	}
	parsed.Path = "/1"
	return parsed.String(), nil
}
