package analytics

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestEditRoutes checks rename validation, clearing and reanalysis requests over HTTP.
func TestEditRoutes(t *testing.T) {
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(fakeReader{}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	if err := handler.RegisterRoutes(router.Group("/api/v1/admin/analytics")); err != nil {
		t.Fatal(err)
	}
	call := func(method, path, body string) (int, string) {
		recorder := httptest.NewRecorder()
		request := httptest.NewRequest(method, path, strings.NewReader(body))
		request.Header.Set("Content-Type", "application/json")
		router.ServeHTTP(recorder, request)
		return recorder.Code, recorder.Body.String()
	}
	for _, tc := range []struct {
		method, path, body string
		status             int
		contains           string
	}{
		{http.MethodPut, "/api/v1/admin/analytics/topics/topic-1/name", `{"name":" Giá vàng "}`, 200, `"override":" Giá vàng "`},
		{http.MethodPut, "/api/v1/admin/analytics/topics/topic-1/name", `{"name":null}`, 200, `"override":null`},
		{http.MethodPut, "/api/v1/admin/analytics/topics/topic-1/name", `{"name":"  "}`, 422, "name"},
		{http.MethodPut, "/api/v1/admin/analytics/trends/trend-1/title", `{"title":"` + strings.Repeat("a", 161) + `"}`, 422, "title"},
		{http.MethodPut, "/api/v1/admin/analytics/trends/trend-1/title", `{"title":"Olympia chung kết"}`, 200, "Olympia"},
		{http.MethodPost, "/api/v1/admin/analytics/topics/topic-1/reanalyze", ``, 200, "requested_at"},
		{http.MethodPost, "/api/v1/admin/analytics/trends/trend-1/reanalyze", ``, 200, "trend-1"},
	} {
		if status, body := call(tc.method, tc.path, tc.body); status != tc.status || !strings.Contains(body, tc.contains) {
			t.Errorf("%s %s %s: %d %s", tc.method, tc.path, tc.body, status, body)
		}
	}
}

// TestEditsPersistAgainstMongo checks stored overrides, snapshot output, the history and not-found errors.
func TestEditsPersistAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	database := client.Database(fmt.Sprintf("analytics_edits_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	base := time.Date(2026, 11, 23, 8, 0, 0, 0, time.UTC)
	if _, err := database.Collection("topics").InsertOne(ctx, bson.M{"_id": "topic-x", "name": "x", "created_at": base, "last_seen_at": base, "size": int32(3), "keywords": bson.A{}}); err != nil {
		t.Fatal(err)
	}
	if _, err := database.Collection("trends").InsertOne(ctx, bson.M{"_id": "trend-x", "topic_id": "topic-x", "title": "x", "status": "RISING", "created_at": base, "updated_at": base}); err != nil {
		t.Fatal(err)
	}
	repository, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	repository.now = func() time.Time { return base }
	name, title := "Giá vàng tăng", "Giá vàng lập đỉnh"
	if _, err := repository.Rename(ctx, ActionSubjectTopic, "missing", &name); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("missing topic: %v", err)
	}
	empty := " "
	if _, err := repository.Rename(ctx, ActionSubjectTrend, "trend-x", &empty); !errors.Is(err, ErrInvalidActionValue) {
		t.Fatalf("empty title: %v", err)
	}
	if _, err := repository.Rename(ctx, ActionSubjectTopic, "topic-x", &name); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.Rename(ctx, ActionSubjectTrend, "trend-x", &title); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.RequestReanalysis(ctx, ActionSubjectTrend, "trend-x"); err != nil {
		t.Fatal(err)
	}
	if _, err := repository.RequestReanalysis(ctx, ActionSubjectTopic, "missing"); !errors.Is(err, ErrTopicNotFound) {
		t.Fatalf("missing reanalysis: %v", err)
	}
	snapshot, err := repository.Snapshot(ctx, "")
	if err != nil || len(snapshot.Topics) != 1 || len(snapshot.Trends) != 1 {
		t.Fatalf("snapshot: %v %+v", err, snapshot)
	}
	if topic := snapshot.Topics[0]; topic.NameOverride == nil || *topic.NameOverride != name || topic.Name != "x" {
		t.Fatalf("topic override: %+v", topic)
	}
	if trend := snapshot.Trends[0]; trend.TitleOverride == nil || *trend.TitleOverride != title || trend.ReanalyzeRequestedAt == nil || *trend.ReanalyzeRequestedAt != format(base) {
		t.Fatalf("trend override: %+v", trend)
	}
	if _, err := repository.Rename(ctx, ActionSubjectTopic, "topic-x", nil); err != nil {
		t.Fatal(err)
	}
	actions, err := repository.ListActions(ctx, "topic-x")
	if err != nil || len(actions) != 2 || actions[0].Action != ActionRename {
		t.Fatalf("history: %v %+v", err, actions)
	}
	if snapshot, _ := repository.Snapshot(ctx, ""); snapshot.Topics[0].NameOverride != nil {
		t.Fatalf("cleared name must be null: %+v", snapshot.Topics[0].NameOverride)
	}
}
