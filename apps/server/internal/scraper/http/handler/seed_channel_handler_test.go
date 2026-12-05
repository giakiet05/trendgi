package handler_test

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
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

// fakeSeedRepository records transport-to-service inputs without duplicating storage.
type fakeSeedRepository struct {
	seed        model.SeedChannel
	page        model.SeedChannelPage
	query       model.SeedChannelListOptions
	replacement model.SeedChannelReplacement
	source      model.Source
	id          string
	err         error
	calls       int
}

// List records source and query and returns the configured page.
func (r *fakeSeedRepository) List(_ context.Context, source model.Source, query model.SeedChannelListOptions) (model.SeedChannelPage, error) {
	r.calls++
	r.source, r.query = source, query
	return r.page, r.err
}

// Create records the normalized seed and returns it as persisted data.
func (r *fakeSeedRepository) Create(_ context.Context, seed model.SeedChannel) (model.SeedChannel, error) {
	r.calls++
	r.seed = seed
	return seed, r.err
}

// Replace records mutable input and returns the configured saved seed.
func (r *fakeSeedRepository) Replace(_ context.Context, source model.Source, id string, replacement model.SeedChannelReplacement) (model.SeedChannel, error) {
	r.calls++
	r.source, r.id, r.replacement = source, id, replacement
	return r.seed, r.err
}

// TestSeedHTTPCreateSourcePayloads verifies full POST flows through the real service.
func TestSeedHTTPCreateSourcePayloads(t *testing.T) {
	for _, test := range []struct {
		source string
		target string
		config string
		want   string
	}{
		{"threads", " @TheAnh28 ", "null", "theanh28"},
		{"tiktok", " @Creator.Name ", "null", "creator.name"},
		{"youtube", "UCabsTV34JwALXKGMqHpvUiA", `{"group":"news"}`, "UCabsTV34JwALXKGMqHpvUiA"},
		{"youtube", "UCabsTV34JwALXKGMqHpvUiA", `null`, "UCabsTV34JwALXKGMqHpvUiA"},
		{"news", " VnExpress ", `{"publisher_id":"vnexpress.net","rss_index_url":"https://vnexpress.net/rss","default_timezone":"Asia/Ho_Chi_Minh"}`, "vnexpress"},
	} {
		t.Run(test.source+test.config, func(t *testing.T) {
			repository := &fakeSeedRepository{}
			router := newSeedHTTPRouter(t, repository)
			body := `{"target_key":"` + test.target + `","display_name":" Name ","channel_config":` + test.config + `,"is_active":false}`
			recorder := performConfigRequest(t, router, http.MethodPost, "/api/v1/admin/scrapers/"+test.source+"/seed-channels", body, "application/json")
			if recorder.Code != http.StatusCreated {
				t.Fatalf("expected 201, got %d: %s", recorder.Code, recorder.Body.String())
			}
			data := decodeResponseBody(t, recorder)["data"].(map[string]any)
			if data["target_key"] != test.want || data["display_name"] != "Name" || data["is_active"] != false {
				t.Fatalf("unexpected normalized response: %#v", data)
			}
			if recorder.Header().Get("Location") != "/api/v1/admin/scrapers/"+test.source+"/seed-channels/"+data["id"].(string) {
				t.Fatal("missing or invalid Location header")
			}
			if (test.source == "threads" || test.source == "tiktok") && data["channel_config"] != nil {
				t.Fatal("expected explicit null config")
			}
			if _, exists := data["_id"]; exists {
				t.Fatal("BSON identity leaked into API")
			}
		})
	}
}

// TestSeedHTTPStrictBodies verifies transport and nested source-specific validation.
func TestSeedHTTPStrictBodies(t *testing.T) {
	valid := `{"target_key":"user","display_name":"Name","channel_config":null,"is_active":true}`
	for _, test := range []struct {
		name   string
		source string
		body   string
		status int
		field  string
	}{
		{"malformed", "threads", "{", 400, ""},
		{"multiple values", "threads", valid + ` {}`, 400, ""},
		{"array root", "threads", `[]`, 400, ""},
		{"null root", "threads", `null`, 400, ""},
		{"missing target", "threads", `{"display_name":"Name","channel_config":null,"is_active":true}`, 422, "target_key"},
		{"missing config", "threads", `{"target_key":"user","display_name":"Name","is_active":true}`, 422, "channel_config"},
		{"missing active", "threads", `{"target_key":"user","display_name":"Name","channel_config":null}`, 422, "is_active"},
		{"null active", "threads", strings.Replace(valid, `true`, `null`, 1), 422, "is_active"},
		{"empty name", "threads", strings.Replace(valid, `"Name"`, `" "`, 1), 422, "display_name"},
		{"unknown root", "threads", strings.Replace(valid, `"is_active":true`, `"is_active":true,"extra":1`, 1), 422, "extra"},
		{"wrong active type", "threads", strings.Replace(valid, `true`, `"true"`, 1), 422, "is_active"},
		{"Threads object config", "threads", strings.Replace(valid, `null`, `{}`, 1), 422, "channel_config"},
		{"YouTube unknown field", "youtube", strings.Replace(valid, `null`, `{"publisher_id":"example"}`, 1), 422, "channel_config.publisher_id"},
		{"News unknown field", "news", strings.Replace(valid, `null`, `{"group":"news"}`, 1), 422, "channel_config.group"},
		{"News wrong object", "news", strings.Replace(valid, `null`, `[]`, 1), 422, "channel_config"},
		{"News feed wrong type", "news", strings.Replace(valid, `null`, `{"publisher_id":"example.com","feed_urls":"https://example.com/rss"}`, 1), 422, "channel_config.feed_urls"},
		{"News missing config", "news", valid, 422, "channel_config"},
		{"News null publisher", "news", strings.Replace(valid, `null`, `{"publisher_id":null,"feed_urls":["https://example.com/rss"]}`, 1), 422, "channel_config.publisher_id"},
	} {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeSeedRepository{}
			recorder := performConfigRequest(t, newSeedHTTPRouter(t, repository), http.MethodPost,
				"/api/v1/admin/scrapers/"+test.source+"/seed-channels", test.body, "application/json")
			if recorder.Code != test.status || repository.calls != 0 {
				t.Fatalf("expected %d/no storage calls, got %d/%d: %s", test.status, recorder.Code, repository.calls, recorder.Body.String())
			}
			if test.field != "" {
				details := decodeResponseBody(t, recorder)["error"].(map[string]any)["details"].([]any)
				if details[0].(map[string]any)["field"] != test.field {
					t.Fatalf("expected invalid field %q, got %#v", test.field, details)
				}
			}
		})
	}
}

// TestSeedHTTPListPagination verifies filter/sort mapping and page metadata.
func TestSeedHTTPListPagination(t *testing.T) {
	repository := &fakeSeedRepository{page: model.SeedChannelPage{
		Items: []model.SeedChannel{seedHTTPFixture()}, TotalItems: 41,
	}}
	router := newSeedHTTPRouter(t, repository)
	recorder := performConfigRequest(t, router, http.MethodGet,
		"/api/v1/admin/scrapers/threads/seed-channels?filter[is_active]=false&page[number]=2&page[size]=20&sort=-updated_at", "", "")
	if recorder.Code != 200 {
		t.Fatalf("unexpected list response: %s", recorder.Body.String())
	}
	if repository.query.IsActive == nil || *repository.query.IsActive || repository.query.PageNumber != 2 || repository.query.Sort != model.SeedChannelSortUpdatedAt || !repository.query.Descending {
		t.Fatalf("unexpected repository query: %#v", repository.query)
	}
	meta := decodeResponseBody(t, recorder)["meta"].(map[string]any)
	page := meta["page"].(map[string]any)
	if page["total_items"] != float64(41) || page["total_pages"] != float64(3) || page["number"] != float64(2) || meta["request_id"] != recorder.Header().Get("X-Request-ID") {
		t.Fatalf("unexpected list metadata: %#v", meta)
	}
	repository.page = model.SeedChannelPage{}
	recorder = performConfigRequest(t, router, http.MethodGet, "/api/v1/admin/scrapers/threads/seed-channels", "", "")
	if !strings.Contains(recorder.Body.String(), `"data":[]`) || !strings.Contains(recorder.Body.String(), `"total_pages":0`) {
		t.Fatalf("empty page must be an array: %s", recorder.Body.String())
	}
}

// TestSeedHTTPRejectsInvalidQueries verifies closed query parameters and GET bodies.
func TestSeedHTTPRejectsInvalidQueries(t *testing.T) {
	for _, query := range []string{"extra=1", "page[size]=0", "page[size]=101", "page[number]=0", "page[number]=x", "page[number]=9223372036854775807&page[size]=100", "filter[is_active]=1", "sort=source", "sort=--created_at", "sort=", "page[size]=1&page[size]=2", "bad=%ZZ"} {
		t.Run(query, func(t *testing.T) {
			repository := &fakeSeedRepository{}
			recorder := performConfigRequest(t, newSeedHTTPRouter(t, repository), http.MethodGet,
				"/api/v1/admin/scrapers/threads/seed-channels?"+query, "", "")
			if recorder.Code != 400 || repository.calls != 0 || !strings.Contains(recorder.Body.String(), `"code":"INVALID_QUERY_PARAMETER"`) {
				t.Fatalf("invalid query was not rejected: %d %s", recorder.Code, recorder.Body.String())
			}
		})
	}
	repository := &fakeSeedRepository{}
	recorder := performConfigRequest(t, newSeedHTTPRouter(t, repository), http.MethodGet,
		"/api/v1/admin/scrapers/threads/seed-channels", `{}`, "application/json")
	if recorder.Code != 400 || repository.calls != 0 {
		t.Fatal("GET body was accepted")
	}
}

// TestSeedHTTPReplaceAndErrors verifies PUT ownership inputs and stable error codes.
func TestSeedHTTPReplaceAndErrors(t *testing.T) {
	seed := seedHTTPFixture()
	body := `{"target_key":"@User","display_name":"Name","channel_config":null,"is_active":false}`
	for _, test := range []struct {
		name   string
		source string
		id     string
		err    error
		status int
		code   string
	}{
		{"success", "threads", seed.ID, nil, 200, ""},
		{"wrong source", "unknown", seed.ID, nil, 404, "SCRAPER_NOT_FOUND"},
		{"bad ID", "threads", "invalid", nil, 400, "MALFORMED_REQUEST"},
		{"missing", "threads", seed.ID, model.ErrSeedChannelNotFound, 404, "SEED_CHANNEL_NOT_FOUND"},
		{"duplicate", "threads", seed.ID, model.ErrDuplicateSeedChannel, 409, "DUPLICATE_SEED_CHANNEL"},
		{"unavailable", "threads", seed.ID, model.ErrDatabaseUnavailable, 503, "DATABASE_UNAVAILABLE"},
		{"unexpected", "threads", seed.ID, errors.New("sensitive storage detail"), 500, "INTERNAL_SERVER_ERROR"},
	} {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeSeedRepository{seed: seed, err: test.err}
			recorder := performConfigRequest(t, newSeedHTTPRouter(t, repository), http.MethodPut,
				"/api/v1/admin/scrapers/"+test.source+"/seed-channels/"+test.id, body, "application/json")
			if recorder.Code != test.status {
				t.Fatalf("expected %d, got %d: %s", test.status, recorder.Code, recorder.Body.String())
			}
			if test.code != "" && !strings.Contains(recorder.Body.String(), `"code":"`+test.code+`"`) {
				t.Fatalf("unexpected public code: %s", recorder.Body.String())
			}
			if strings.Contains(recorder.Body.String(), "sensitive storage detail") {
				t.Fatal("internal storage error leaked")
			}
			if test.status == 200 && (repository.source != model.SourceThreads || repository.id != seed.ID || repository.replacement.IsActive || repository.replacement.TargetKey != "user") {
				t.Fatalf("unexpected PUT arguments: %#v", repository)
			}
		})
	}
}

// TestSeedHTTPConstructors verifies nil dependencies fail before registration.
func TestSeedHTTPConstructors(t *testing.T) {
	service, err := scraperservice.NewSeedChannelService(&fakeSeedRepository{})
	if err != nil {
		t.Fatal(err)
	}
	handler, err := scraperhandler.NewSeedChannelHandler(service, discardTestLogger())
	if err != nil {
		t.Fatal(err)
	}
	if _, err := scraperhandler.NewSeedChannelHandler(nil, discardTestLogger()); err == nil {
		t.Fatal("accepted nil service")
	}
	if _, err := scraperhandler.NewSeedChannelHandler(service, nil); err == nil {
		t.Fatal("accepted nil logger")
	}
	if err := scraperrouter.RegisterSeedChannelRoutes(nil, handler); err == nil {
		t.Fatal("accepted nil group")
	}
	gin.SetMode(gin.ReleaseMode)
	if err := scraperrouter.RegisterSeedChannelRoutes(gin.New().Group("/api/v1/admin/scrapers/:source"), nil); err == nil {
		t.Fatal("accepted nil handler")
	}
}

// newSeedHTTPRouter composes real seed transport and business logic for tests.
func newSeedHTTPRouter(t *testing.T, repository scraperservice.SeedChannelRepository) http.Handler {
	t.Helper()
	service, err := scraperservice.NewSeedChannelService(repository)
	if err != nil {
		t.Fatal(err)
	}
	handler, err := scraperhandler.NewSeedChannelHandler(service, discardTestLogger())
	if err != nil {
		t.Fatal(err)
	}
	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	router.Use(httpserver.RequestID())
	if err := scraperrouter.RegisterSeedChannelRoutes(router.Group("/api/v1/admin/scrapers/:source"), handler); err != nil {
		t.Fatal(err)
	}
	return router
}

// seedHTTPFixture returns an existing seed for list and replace responses.
func seedHTTPFixture() model.SeedChannel {
	return model.SeedChannel{
		ID: "019a0000-0000-7000-8000-000000000001", Source: model.SourceThreads,
		TargetKey: "user", DisplayName: "Name", IsActive: false,
		CreatedAt: time.Date(2026, 11, 1, 1, 0, 0, 0, time.UTC),
		UpdatedAt: time.Date(2026, 11, 1, 2, 0, 0, 0, time.UTC),
	}
}

// TestSeedHTTPRejectsNonJSONContent verifies the shared decoder is used by seeds.
func TestSeedHTTPRejectsNonJSONContent(t *testing.T) {
	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodPost, "/api/v1/admin/scrapers/threads/seed-channels", strings.NewReader(`{}`))
	request.Header.Set("Content-Type", "text/plain")
	newSeedHTTPRouter(t, &fakeSeedRepository{}).ServeHTTP(recorder, request)
	if recorder.Code != http.StatusBadRequest {
		t.Fatalf("expected 400, got %d", recorder.Code)
	}
}

// Delete records source/ID and returns the configured error.
func (r *fakeSeedRepository) Delete(_ context.Context, source model.Source, id string) error {
	r.calls++
	r.source, r.id = source, id
	return r.err
}

// TestSeedHTTPDelete verifies 200 `{deleted: true}` on success, 404 for a missing seed and 4xx for a malformed ID.
func TestSeedHTTPDelete(t *testing.T) {
	const id = "01963d6e-0000-7000-8000-000000000002"
	repository := &fakeSeedRepository{}
	recorder := performConfigRequest(t, newSeedHTTPRouter(t, repository), http.MethodDelete, "/api/v1/admin/scrapers/facebook/seed-channels/"+id, "", "")
	if recorder.Code != http.StatusOK || repository.source != model.SourceFacebook || repository.id != id {
		t.Fatalf("delete: code=%d source=%q id=%q", recorder.Code, repository.source, repository.id)
	}
	missing := &fakeSeedRepository{err: model.ErrSeedChannelNotFound}
	if recorder := performConfigRequest(t, newSeedHTTPRouter(t, missing), http.MethodDelete, "/api/v1/admin/scrapers/facebook/seed-channels/"+id, "", ""); recorder.Code != http.StatusNotFound {
		t.Fatalf("missing seed code = %d, want 404", recorder.Code)
	}
	malformed := &fakeSeedRepository{}
	if recorder := performConfigRequest(t, newSeedHTTPRouter(t, malformed), http.MethodDelete, "/api/v1/admin/scrapers/facebook/seed-channels/bad", "", ""); recorder.Code < 400 || recorder.Code >= 500 || malformed.calls != 0 {
		t.Fatalf("malformed ID code = %d calls = %d", recorder.Code, malformed.calls)
	}
}
