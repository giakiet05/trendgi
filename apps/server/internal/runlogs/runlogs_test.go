package runlogs

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestQueryValidate covers defaults, limits, cursor and level checks.
func TestQueryValidate(t *testing.T) {
	valid := Query{RunID: "run", Kind: KindPipeline}
	if err := valid.Validate(); err != nil || valid.Limit != DefaultLimit {
		t.Fatalf("default limit: %v %d", err, valid.Limit)
	}
	for name, q := range map[string]Query{
		"missing run":  {Kind: KindPipeline},
		"unknown kind": {RunID: "run", Kind: "OTHER"},
		"bad cursor":   {RunID: "run", Kind: KindPipeline, After: "nope"},
		"bad level":    {RunID: "run", Kind: KindPipeline, MinLevel: "LOUD"},
		"limit high":   {RunID: "run", Kind: KindPipeline, Limit: MaxLimit + 1},
		"limit low":    {RunID: "run", Kind: KindPipeline, Limit: -1},
	} {
		if err := q.Validate(); !errors.Is(err, ErrInvalidQuery) {
			t.Errorf("%s: expected ErrInvalidQuery, got %v", name, err)
		}
	}
}

// fakeReader records the query and returns a configured page or error.
type fakeReader struct {
	query Query
	page  Page
	err   error
}

// List records the query after validating it like the repository does.
func (f *fakeReader) List(_ context.Context, q Query) (Page, error) {
	f.query = q
	if err := q.Validate(); err != nil {
		return Page{}, err
	}
	return f.page, f.err
}

// TestHandlerRoutesAndErrors checks kind routing, query parsing and error mapping.
func TestHandlerRoutesAndErrors(t *testing.T) {
	gin.SetMode(gin.TestMode)
	reader := &fakeReader{page: Page{Items: []Entry{{ID: "a", Message: "job started", Level: "INFO"}}, Next: "a"}}
	handler, err := NewHandler(reader, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	api := router.Group("/api/v1/admin")
	if err := RegisterRoutes(api.Group("/pipeline"), api.Group("/scrapers"), handler); err != nil {
		t.Fatal(err)
	}
	get := func(path string) *httptest.ResponseRecorder {
		recorder := httptest.NewRecorder()
		router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, path, nil))
		return recorder
	}
	recorder := get("/api/v1/admin/pipeline/runs/run-1/logs?step=EMBED_DOCUMENTS&level=warning&limit=20")
	if recorder.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", recorder.Code, recorder.Body)
	}
	if q := reader.query; q.RunID != "run-1" || q.Kind != KindPipeline || q.Step != "EMBED_DOCUMENTS" || q.MinLevel != "WARNING" || q.Limit != 20 {
		t.Fatalf("unexpected query %+v", q)
	}
	var body struct {
		Data Page `json:"data"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil || len(body.Data.Items) != 1 || body.Data.Next != "a" {
		t.Fatalf("unexpected body %s", recorder.Body)
	}
	if get("/api/v1/admin/scrapers/runs/run-2/logs?target=user"); reader.query.Kind != KindScraper || reader.query.Target != "user" {
		t.Fatalf("scraper route used %+v", reader.query)
	}
	for _, path := range []string{"/api/v1/admin/pipeline/runs/run-1/logs?limit=x", "/api/v1/admin/pipeline/runs/run-1/logs?after=zz"} {
		if code := get(path).Code; code != http.StatusBadRequest {
			t.Errorf("%s: expected 400, got %d", path, code)
		}
	}
	reader.err = ErrDatabaseUnavailable
	if code := get("/api/v1/admin/pipeline/runs/run-1/logs").Code; code != http.StatusServiceUnavailable {
		t.Fatalf("expected 503, got %d", code)
	}
}

// TestRepositoryAgainstMongo reads Processor-shaped lines and appends scraper lines.
func TestRepositoryAgainstMongo(t *testing.T) {
	uri := os.Getenv("MONGODB_TEST_URI")
	if uri == "" {
		t.Skip("MONGODB_TEST_URI is required for MongoDB integration tests")
	}
	ctx := context.Background()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatalf("connect: %v", err)
	}
	database := client.Database(fmt.Sprintf("runlogs_test_%d", time.Now().UnixNano()))
	t.Cleanup(func() { _ = database.Drop(ctx); _ = client.Disconnect(ctx) })
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatal(err)
	}
	if err := EnsureIndexes(ctx, database); err != nil {
		t.Fatalf("indexes must be idempotent: %v", err)
	}
	at := time.Date(2026, 11, 23, 10, 0, 0, 0, time.UTC)
	// Shaped like trend_processor.storage.run_logs writes them.
	var documents []any
	for i, line := range []struct{ step, level, message string }{
		{"SEAL_INPUT", "INFO", "job started"}, {"EMBED_DOCUMENTS", "INFO", "batch 1/3"},
		{"EMBED_DOCUMENTS", "WARNING", "modal retry"}, {"EMBED_DOCUMENTS", "ERROR", "job failed"},
	} {
		documents = append(documents, bson.M{"_id": bson.NewObjectID(), "kind": KindPipeline, "run_id": "run-p", "step": line.step, "attempt": int32(1),
			"job_id": "job", "at": at.Add(time.Duration(i) * time.Second), "level": line.level, "logger": "trend_processor.worker",
			"message": line.message, "fields": bson.M{"counts": bson.M{"items": int32(10)}}, "exception": nil})
	}
	if _, err := database.Collection(Collection).InsertMany(ctx, documents); err != nil {
		t.Fatal(err)
	}
	repo, err := NewRepository(database)
	if err != nil {
		t.Fatal(err)
	}
	first, err := repo.List(ctx, Query{RunID: "run-p", Kind: KindPipeline, Limit: 2})
	if err != nil || len(first.Items) != 2 || first.Items[0].Message != "job started" || first.Items[1].Step != "EMBED_DOCUMENTS" {
		t.Fatalf("first page: %v %+v", err, first)
	}
	rest, err := repo.List(ctx, Query{RunID: "run-p", Kind: KindPipeline, After: first.Next})
	if err != nil || len(rest.Items) != 2 || rest.Items[1].Message != "job failed" {
		t.Fatalf("after cursor: %v %+v", err, rest)
	}
	empty, err := repo.List(ctx, Query{RunID: "run-p", Kind: KindPipeline, After: rest.Next})
	if err != nil || len(empty.Items) != 0 || empty.Next != rest.Next {
		t.Fatalf("caught-up read must keep the cursor: %v %+v", err, empty)
	}
	warnings, err := repo.List(ctx, Query{RunID: "run-p", Kind: KindPipeline, Step: "EMBED_DOCUMENTS", MinLevel: "WARNING"})
	if err != nil || len(warnings.Items) != 2 {
		t.Fatalf("level filter: %v %+v", err, warnings)
	}
	if seq, err := repo.LastScraperSeq(ctx, "run-s"); err != nil || seq != 0 {
		t.Fatalf("empty scraper run: %d %v", seq, err)
	}
	trace := "Traceback: CHALLENGE_REQUIRED"
	lines := []ScraperLine{
		{Seq: 1, At: at, Level: "INFO", Logger: "scraper.tiktok", Message: "target_started", Fields: map[string]any{"target_id": "user-a"}},
		{Seq: 2, At: at.Add(time.Second), Level: "ERROR", Logger: "scraper.tiktok", Message: "poll_failed", Exception: &trace},
	}
	if err := repo.AppendScraper(ctx, "run-s", lines); err != nil {
		t.Fatal(err)
	}
	if seq, err := repo.LastScraperSeq(ctx, "run-s"); err != nil || seq != 2 {
		t.Fatalf("last seq: %d %v", seq, err)
	}
	byTarget, err := repo.List(ctx, Query{RunID: "run-s", Kind: KindScraper, Target: "user-a"})
	if err != nil || len(byTarget.Items) != 1 || byTarget.Items[0].Target != "user-a" {
		t.Fatalf("target filter: %v %+v", err, byTarget)
	}
	scraper, err := repo.List(ctx, Query{RunID: "run-s", Kind: KindScraper})
	if err != nil || len(scraper.Items) != 2 || scraper.Items[1].Exception == nil || *scraper.Items[1].Exception != trace {
		t.Fatalf("scraper lines: %v %+v", err, scraper)
	}
	if other, err := repo.List(ctx, Query{RunID: "run-s", Kind: KindPipeline}); err != nil || len(other.Items) != 0 {
		t.Fatalf("kinds must not mix: %v %+v", err, other)
	}
}
