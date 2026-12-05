package handler_test

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/httpserver"
	scraperhandler "github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	scraperrouter "github.com/giakiet05/thesis/apps/server/internal/scraper/http/router"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	scraperservice "github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"github.com/gin-gonic/gin"
)

// fakeKeywordRepository records HTTP-to-service arguments and controlled failures.
type fakeKeywordRepository struct {
	keyword     model.ScraperKeyword
	page        model.KeywordPage
	source      model.Source
	id          string
	options     model.KeywordListOptions
	replacement model.KeywordReplacement
	err         error
	calls       int
}

// List records list inputs and returns the configured page.
func (r *fakeKeywordRepository) List(_ context.Context, source model.Source, options model.KeywordListOptions) (model.KeywordPage, error) {
	r.calls++
	r.source, r.options = source, options
	return r.page, r.err
}

// Create returns the service-generated keyword without implementing persistence.
func (r *fakeKeywordRepository) Create(_ context.Context, keyword model.ScraperKeyword) (model.ScraperKeyword, error) {
	r.calls++
	r.keyword = keyword
	return keyword, r.err
}

// Replace records ownership/mutable fields and returns the configured model.
func (r *fakeKeywordRepository) Replace(_ context.Context, source model.Source, id string, replacement model.KeywordReplacement) (model.ScraperKeyword, error) {
	r.calls++
	r.source, r.id, r.replacement = source, id, replacement
	return r.keyword, r.err
}

// Archive records source/ID and returns the configured keyword or error.
func (r *fakeKeywordRepository) Archive(_ context.Context, source model.Source, id string, _ time.Time) (model.ScraperKeyword, error) {
	r.calls++
	r.source, r.id = source, id
	return r.keyword, r.err
}

// Restore records source/ID and returns the configured keyword or error.
func (r *fakeKeywordRepository) Restore(_ context.Context, source model.Source, id string, _ time.Time, _ *time.Duration) (model.ScraperKeyword, error) {
	r.calls++
	r.source, r.id = source, id
	return r.keyword, r.err
}

// TestKeywordHTTPCreate verifies normalized JSON, provenance, correlation, and Location.
func TestKeywordHTTPCreate(t *testing.T) {
	for _, source := range []string{"threads", "tiktok", "youtube"} {
		t.Run(source, func(t *testing.T) {
			recorder := performConfigRequest(t, newKeywordHTTPRouter(t, &fakeKeywordRepository{}), http.MethodPost, "/api/v1/admin/scrapers/"+source+"/keywords", `{"query":"  ĐẾN   VIỆT NAM ","is_active":false}`, "application/json")
			if recorder.Code != 201 {
				t.Fatalf("bad creation: %d %s", recorder.Code, recorder.Body.String())
			}
			body := decodeResponseBody(t, recorder)
			data := body["data"].(map[string]any)
			origin := data["origin"].(map[string]any)
			if data["query"] != "đến việt nam" || data["source"] != source || data["is_active"] != false || origin["type"] != "USER" || origin["topic_id"] != nil || data["created_at"] != data["updated_at"] || body["success"] != true {
				t.Fatalf("unexpected payload: %#v", body)
			}
			if recorder.Header().Get("Location") != "/api/v1/admin/scrapers/"+source+"/keywords/"+data["id"].(string) || recorder.Header().Get("X-Request-ID") == "" {
				t.Fatal("missing location or request ID")
			}
			if _, exists := data["_id"]; exists {
				t.Fatal("BSON identity leaked")
			}
		})
	}
}

// TestKeywordHTTPRejectsInput verifies strict bodies, source capability, and UUID errors.
func TestKeywordHTTPRejectsInput(t *testing.T) {
	for _, test := range []struct {
		name, method, source, suffix, body, media, code string
		status                                          int
	}{
		{"malformed", "POST", "threads", "", "{", "application/json", "MALFORMED_REQUEST", 400},
		{"multiple", "POST", "threads", "", `{} {}`, "application/json", "MALFORMED_REQUEST", 400},
		{"array", "POST", "threads", "", `[]`, "application/json", "MALFORMED_REQUEST", 400},
		{"null root", "POST", "threads", "", `null`, "application/json", "MALFORMED_REQUEST", 400},
		{"missing query", "POST", "threads", "", `{"is_active":true}`, "application/json", "VALIDATION_FAILED", 422},
		{"null query", "POST", "threads", "", `{"query":null,"is_active":true}`, "application/json", "VALIDATION_FAILED", 422},
		{"missing active", "POST", "threads", "", `{"query":"x"}`, "application/json", "VALIDATION_FAILED", 422},
		{"null active", "POST", "threads", "", `{"query":"x","is_active":null}`, "application/json", "VALIDATION_FAILED", 422},
		{"wrong query", "POST", "threads", "", `{"query":12,"is_active":true}`, "application/json", "VALIDATION_FAILED", 422},
		{"empty query", "POST", "threads", "", `{"query":"  ","is_active":true}`, "application/json", "VALIDATION_FAILED", 422},
		{"read only origin", "POST", "threads", "", `{"query":"x","is_active":true,"origin":{"type":"TOPIC"}}`, "application/json", "VALIDATION_FAILED", 422},
		{"read only source", "POST", "threads", "", `{"query":"x","is_active":true,"source":"tiktok"}`, "application/json", "VALIDATION_FAILED", 422},
		{"non JSON", "POST", "threads", "", `{}`, "text/plain", "MALFORMED_REQUEST", 400},
		{"invalid source", "POST", "unknown", "", `{}`, "application/json", "SCRAPER_NOT_FOUND", 404},
		{"news list", "GET", "news", "", "", "", "SOURCE_CAPABILITY_UNSUPPORTED", 422},
		{"news create", "POST", "news", "", `{}`, "application/json", "SOURCE_CAPABILITY_UNSUPPORTED", 422},
		{"news replace", "PUT", "news", "/bad", `{}`, "application/json", "SOURCE_CAPABILITY_UNSUPPORTED", 422},
		{"bad ID", "PUT", "threads", "/bad", `{"query":"x","is_active":true}`, "application/json", "MALFORMED_REQUEST", 400},
		{"GET body", "GET", "threads", "", `{}`, "application/json", "MALFORMED_REQUEST", 400},
		{"invalid query", "GET", "threads", "?filter[origin]=bad", "", "", "INVALID_QUERY_PARAMETER", 400},
	} {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeKeywordRepository{}
			recorder := performConfigRequest(t, newKeywordHTTPRouter(t, repository), test.method, "/api/v1/admin/scrapers/"+test.source+"/keywords"+test.suffix, test.body, test.media)
			if recorder.Code != test.status || repository.calls != 0 {
				t.Fatalf("expected %d/no calls, got %d/%d: %s", test.status, recorder.Code, repository.calls, recorder.Body.String())
			}
			if code := decodeResponseBody(t, recorder)["error"].(map[string]any)["code"]; code != test.code {
				t.Fatalf("expected %s, got %v", test.code, code)
			}
		})
	}
}

// TestKeywordHTTPListAndReplace verifies page metadata, source ownership, and provenance.
func TestKeywordHTTPListAndReplace(t *testing.T) {
	when := time.Date(2026, 11, 1, 0, 0, 0, 0, time.UTC)
	topicID := "019a0000-0000-7000-8000-000000000002"
	keyword := model.ScraperKeyword{ID: "019a0000-0000-7000-8000-000000000001", Source: model.SourceThreads, Query: "saved", Origin: model.KeywordOrigin{Type: model.KeywordOriginTopic, TopicID: &topicID}, CreatedAt: when, UpdatedAt: when}
	repository := &fakeKeywordRepository{keyword: keyword, page: model.KeywordPage{Items: []model.ScraperKeyword{keyword}, TotalItems: 21}}
	router := newKeywordHTTPRouter(t, repository)
	recorder := performConfigRequest(t, router, "GET", "/api/v1/admin/scrapers/threads/keywords?filter[is_active]=false&filter[origin]=TOPIC&page[number]=2&sort=-created_at", "", "")
	if recorder.Code != 200 || repository.options.Origin == nil || *repository.options.Origin != model.KeywordOriginTopic || !repository.options.Descending || repository.source != model.SourceThreads {
		t.Fatalf("bad list: %s", recorder.Body.String())
	}
	page := decodeResponseBody(t, recorder)["meta"].(map[string]any)["page"].(map[string]any)
	if page["number"] != float64(2) || page["total_pages"] != float64(2) {
		t.Fatalf("bad page metadata: %#v", page)
	}
	recorder = performConfigRequest(t, router, "PUT", "/api/v1/admin/scrapers/threads/keywords/"+keyword.ID, `{"query":" SAVED ","is_active":false}`, "application/json")
	if recorder.Code != 200 || repository.id != keyword.ID || repository.replacement.Query != "saved" || repository.replacement.IsActive || recorder.Header().Get("Location") != "" {
		t.Fatalf("bad replacement: %s", recorder.Body.String())
	}
	data := decodeResponseBody(t, recorder)["data"].(map[string]any)
	if data["origin"].(map[string]any)["topic_id"] != topicID {
		t.Fatal("lost Topic provenance")
	}
	repository.page = model.KeywordPage{}
	recorder = performConfigRequest(t, router, "GET", "/api/v1/admin/scrapers/threads/keywords", "", "")
	if recorder.Code != 200 || len(decodeResponseBody(t, recorder)["data"].([]any)) != 0 {
		t.Fatalf("empty page must be an array: %s", recorder.Body.String())
	}
}

// TestKeywordHTTPPersistenceErrors checks stable public codes and sanitized failures.
func TestKeywordHTTPPersistenceErrors(t *testing.T) {
	for _, test := range []struct {
		err    error
		status int
		code   string
	}{
		{model.ErrDuplicateKeyword, 409, "DUPLICATE_KEYWORD"},
		{model.ErrKeywordNotFound, 404, "KEYWORD_NOT_FOUND"},
		{model.ErrDatabaseUnavailable, 503, "DATABASE_UNAVAILABLE"},
		{errors.New("private database detail"), 500, "INTERNAL_SERVER_ERROR"},
	} {
		recorder := performConfigRequest(t, newKeywordHTTPRouter(t, &fakeKeywordRepository{err: test.err}), "PUT", "/api/v1/admin/scrapers/threads/keywords/019a0000-0000-7000-8000-000000000001", `{"query":"x","is_active":true}`, "application/json")
		if recorder.Code != test.status || decodeResponseBody(t, recorder)["error"].(map[string]any)["code"] != test.code {
			t.Fatalf("bad mapping: %s", recorder.Body.String())
		}
	}
}

// TestKeywordHTTPDependencyChecks rejects missing dependencies before route creation.
func TestKeywordHTTPDependencyChecks(t *testing.T) {
	if _, err := scraperhandler.NewKeywordHandler(nil, discardTestLogger()); err == nil {
		t.Fatal("accepted nil service")
	}
	service, err := scraperservice.NewKeywordService(&fakeKeywordRepository{})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := scraperhandler.NewKeywordHandler(service, nil); err == nil {
		t.Fatal("accepted nil logger")
	}
	if err := scraperrouter.RegisterKeywordRoutes(nil, nil); err == nil {
		t.Fatal("accepted nil group")
	}
	if err := scraperrouter.RegisterKeywordRoutes(gin.New().Group("/"), nil); err == nil {
		t.Fatal("accepted nil handler")
	}
}

// newKeywordHTTPRouter wires real service/handler/routes around the supplied fake repo.
func newKeywordHTTPRouter(t *testing.T, repository scraperservice.KeywordRepository) http.Handler {
	t.Helper()
	service, err := scraperservice.NewKeywordService(repository)
	if err != nil {
		t.Fatal(err)
	}
	handler, err := scraperhandler.NewKeywordHandler(service, discardTestLogger())
	if err != nil {
		t.Fatal(err)
	}
	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	router.Use(httpserver.RequestID())
	if err := scraperrouter.RegisterKeywordRoutes(router.Group("/api/v1/admin/scrapers/:source"), handler); err != nil {
		t.Fatal(err)
	}
	return router
}

// DeleteFromSource records source/ID and returns the configured error.
func (r *fakeKeywordRepository) DeleteFromSource(_ context.Context, source model.Source, id string) error {
	r.calls++
	r.source, r.id = source, id
	return r.err
}

// TestKeywordHTTPDelete verifies 200 `{deleted: true}` on success, 404 for a missing keyword and 400 for a malformed ID.
func TestKeywordHTTPDelete(t *testing.T) {
	const id = "01963d6e-0000-7000-8000-000000000001"
	repository := &fakeKeywordRepository{}
	recorder := performConfigRequest(t, newKeywordHTTPRouter(t, repository), http.MethodDelete, "/api/v1/admin/scrapers/tiktok/keywords/"+id, "", "")
	if recorder.Code != http.StatusOK || repository.source != model.SourceTikTok || repository.id != id || !strings.Contains(recorder.Body.String(), `"deleted":true`) {
		t.Fatalf("delete: code=%d source=%q id=%q body=%q", recorder.Code, repository.source, repository.id, recorder.Body.String())
	}
	missing := &fakeKeywordRepository{err: model.ErrKeywordNotFound}
	if recorder := performConfigRequest(t, newKeywordHTTPRouter(t, missing), http.MethodDelete, "/api/v1/admin/scrapers/tiktok/keywords/"+id, "", ""); recorder.Code != http.StatusNotFound {
		t.Fatalf("missing keyword code = %d, want 404", recorder.Code)
	}
	malformed := &fakeKeywordRepository{}
	if recorder := performConfigRequest(t, newKeywordHTTPRouter(t, malformed), http.MethodDelete, "/api/v1/admin/scrapers/tiktok/keywords/not-a-uuid", "", ""); recorder.Code < 400 || recorder.Code >= 500 || malformed.calls != 0 {
		t.Fatalf("malformed ID code = %d calls = %d, want 4xx without repository call", recorder.Code, malformed.calls)
	}
}

// TestKeywordHTTPListByTopic verifies filter[topic_id] reaches the repository and an empty value is rejected.
func TestKeywordHTTPListByTopic(t *testing.T) {
	repository := &fakeKeywordRepository{}
	recorder := performConfigRequest(t, newKeywordHTTPRouter(t, repository), http.MethodGet, "/api/v1/admin/scrapers/threads/keywords?filter%5Btopic_id%5D=topic-1", "", "")
	if recorder.Code != http.StatusOK || repository.options.TopicID == nil || *repository.options.TopicID != "topic-1" {
		t.Fatalf("list by topic: code=%d options=%+v", recorder.Code, repository.options)
	}
	empty := &fakeKeywordRepository{}
	if recorder := performConfigRequest(t, newKeywordHTTPRouter(t, empty), http.MethodGet, "/api/v1/admin/scrapers/threads/keywords?filter%5Btopic_id%5D=", "", ""); recorder.Code != http.StatusBadRequest && recorder.Code != http.StatusUnprocessableEntity {
		t.Fatalf("empty topic filter code = %d", recorder.Code)
	}
}
