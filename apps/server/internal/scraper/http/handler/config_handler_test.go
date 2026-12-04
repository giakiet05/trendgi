package handler_test

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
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

// fakeConfigRepository records HTTP-driven service calls without persistence behavior.
type fakeConfigRepository struct {
	config      model.ScraperConfig
	err         error
	findCalls   int
	replaceCall struct {
		count       int
		source      model.Source
		revision    int64
		replacement model.ConfigReplacement
	}
}

// FindBySource returns the configured result and records one lookup.
func (r *fakeConfigRepository) FindBySource(_ context.Context, _ model.Source) (model.ScraperConfig, error) {
	r.findCalls++
	return r.config, r.err
}

// Replace returns the configured result and records the service input.
func (r *fakeConfigRepository) Replace(
	_ context.Context,
	source model.Source,
	revision int64,
	replacement model.ConfigReplacement,
) (model.ScraperConfig, error) {
	r.replaceCall.count++
	r.replaceCall.source = source
	r.replaceCall.revision = revision
	r.replaceCall.replacement = replacement
	return r.config, r.err
}

// TestGetConfigReturnsPublicEnvelope verifies route, DTO, timestamp, and request-ID mapping.
func TestGetConfigReturnsPublicEnvelope(t *testing.T) {
	repository := &fakeConfigRepository{config: testConfig()}
	router := newConfigTestRouter(t, repository)

	recorder := performConfigRequest(t, router, http.MethodGet, "/api/v1/admin/scrapers/threads/config", "", "")

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d: %s", recorder.Code, recorder.Body.String())
	}
	body := decodeResponseBody(t, recorder)
	if body["success"] != true {
		t.Fatalf("expected success envelope, got %#v", body)
	}
	data := body["data"].(map[string]any)
	if data["source"] != "threads" || data["revision"] != float64(4) {
		t.Fatalf("unexpected config response: %#v", data)
	}
	if data["created_at"] != "2026-10-28T01:00:00Z" {
		t.Fatalf("expected UTC timestamp, got %#v", data["created_at"])
	}
	meta := body["meta"].(map[string]any)
	if meta["request_id"] != recorder.Header().Get("X-Request-ID") {
		t.Fatalf("request ID mismatch: body=%#v header=%q", meta, recorder.Header().Get("X-Request-ID"))
	}
	if repository.findCalls != 1 {
		t.Fatalf("expected one repository lookup, got %d", repository.findCalls)
	}
}

// TestReplaceConfigPreservesFalseAndNull verifies required false values and override clearing.
func TestReplaceConfigPreservesFalseAndNull(t *testing.T) {
	config := testConfig()
	config.IsEnabled = false
	config.Schedule.IsEnabled = false
	config.RuntimeOverrides = nil
	config.Revision = 5
	repository := &fakeConfigRepository{config: config}
	router := newConfigTestRouter(t, repository)
	body := `{
		"expected_revision":4,
		"is_enabled":false,
		"schedule":{"is_enabled":false,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":30},
		"runtime_overrides":null
	}`

	recorder := performConfigRequest(t, router, http.MethodPut, "/api/v1/admin/scrapers/threads/config", body, "application/json")

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d: %s", recorder.Code, recorder.Body.String())
	}
	if repository.replaceCall.count != 1 || repository.replaceCall.revision != 4 {
		t.Fatalf("unexpected replace call: %#v", repository.replaceCall)
	}
	if repository.replaceCall.replacement.IsEnabled || repository.replaceCall.replacement.Schedule.IsEnabled {
		t.Fatal("explicit false values were not preserved")
	}
	if repository.replaceCall.replacement.RuntimeOverrides != nil {
		t.Fatal("explicit null did not clear runtime overrides")
	}
	response := decodeResponseBody(t, recorder)
	data := response["data"].(map[string]any)
	if data["runtime_overrides"] != nil || data["revision"] != float64(5) {
		t.Fatalf("unexpected replacement response: %#v", data)
	}
}

// TestReplaceConfigMapsRuntimeOverrides verifies nested payload conversion.
func TestReplaceConfigMapsRuntimeOverrides(t *testing.T) {
	config := testConfig()
	config.RuntimeOverrides = &model.RuntimeOverrides{
		SeedItemLimit:      testPointer(100),
		DownloadImages:     testPointer(false),
		TargetDelaySeconds: testPointer(0.0),
	}
	repository := &fakeConfigRepository{config: config}
	router := newConfigTestRouter(t, repository)
	body := `{
		"expected_revision":4,
		"is_enabled":true,
		"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":30},
		"runtime_overrides":{"seed_item_limit":100,"target_delay_seconds":0,"download_images":false}
	}`

	recorder := performConfigRequest(t, router, http.MethodPut, "/api/v1/admin/scrapers/threads/config", body, "application/json")

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d: %s", recorder.Code, recorder.Body.String())
	}
	overrides := repository.replaceCall.replacement.RuntimeOverrides
	if overrides == nil || overrides.SeedItemLimit == nil || *overrides.SeedItemLimit != 100 {
		t.Fatalf("seed limit was not mapped: %#v", overrides)
	}
	if overrides.TargetDelaySeconds == nil || *overrides.TargetDelaySeconds != 0 {
		t.Fatalf("zero delay was not preserved: %#v", overrides)
	}
	if overrides.DownloadImages == nil || *overrides.DownloadImages || !strings.Contains(recorder.Body.String(), `"download_images":false`) {
		t.Fatalf("explicit false was lost: %#v %s", overrides, recorder.Body.String())
	}
}

// TestReplaceConfigRejectsInvalidJSONInputs verifies strict transport validation.
func TestReplaceConfigRejectsInvalidJSONInputs(t *testing.T) {
	validPrefix := `{"expected_revision":4,"is_enabled":true,`
	tests := []struct {
		name        string
		body        string
		contentType string
		status      int
		code        string
		field       string
	}{
		{"malformed", `{`, "application/json", 400, "MALFORMED_REQUEST", ""},
		{"multiple values", `{} {}`, "application/json", 400, "MALFORMED_REQUEST", ""},
		{"null root", `null`, "application/json", 400, "MALFORMED_REQUEST", ""},
		{"array root", `[]`, "application/json", 400, "MALFORMED_REQUEST", ""},
		{"wrong media type", `{}`, "text/plain", 400, "MALFORMED_REQUEST", ""},
		{"unknown root field", validReplaceBody(`null`, `,"extra":true`), "application/json", 422, "VALIDATION_FAILED", "extra"},
		{"unknown schedule field", validPrefix + `"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":30,"extra":true},"runtime_overrides":null}`, "application/json", 422, "VALIDATION_FAILED", "schedule.extra"},
		{"unknown override field", validReplaceBody(`{"extra":true}`, ``), "application/json", 422, "VALIDATION_FAILED", "runtime_overrides.extra"},
		{"wrong revision type", strings.Replace(validReplaceBody(`null`, ``), `"expected_revision":4`, `"expected_revision":"4"`, 1), "application/json", 422, "VALIDATION_FAILED", "expected_revision"},
		{"schedule is array", validPrefix + `"schedule":[],"runtime_overrides":null}`, "application/json", 422, "VALIDATION_FAILED", "schedule"},
		{"overrides is array", validReplaceBody(`[]`, ``), "application/json", 422, "VALIDATION_FAILED", "runtime_overrides"},
		{"missing schedule", `{"expected_revision":4,"is_enabled":true,"runtime_overrides":null}`, "application/json", 422, "VALIDATION_FAILED", "schedule"},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeConfigRepository{config: testConfig()}
			router := newConfigTestRouter(t, repository)
			recorder := performConfigRequest(t, router, http.MethodPut, "/api/v1/admin/scrapers/threads/config", test.body, test.contentType)

			if recorder.Code != test.status {
				t.Fatalf("expected status %d, got %d: %s", test.status, recorder.Code, recorder.Body.String())
			}
			response := decodeResponseBody(t, recorder)
			apiError := response["error"].(map[string]any)
			if apiError["code"] != test.code {
				t.Fatalf("expected code %s, got %#v", test.code, apiError)
			}
			if test.field != "" {
				details := apiError["details"].([]any)
				detail := details[0].(map[string]any)
				if detail["field"] != test.field {
					t.Fatalf("expected field %s, got %#v", test.field, detail)
				}
			}
			if repository.replaceCall.count != 0 {
				t.Fatal("invalid request reached the repository")
			}
		})
	}
}

// TestConfigHandlerMapsServiceErrors verifies stable HTTP error classification.
func TestConfigHandlerMapsServiceErrors(t *testing.T) {
	tests := []struct {
		name   string
		method string
		path   string
		err    error
		status int
		code   string
	}{
		{"unsupported source", http.MethodGet, "/api/v1/admin/scrapers/instagram/config", nil, 404, "SCRAPER_NOT_FOUND"},
		{"revision conflict", http.MethodPut, "/api/v1/admin/scrapers/threads/config", model.ErrConfigRevisionConflict, 409, "CONFIG_REVISION_CONFLICT"},
		{"database unavailable", http.MethodGet, "/api/v1/admin/scrapers/threads/config", model.ErrDatabaseUnavailable, 503, "DATABASE_UNAVAILABLE"},
		{"unexpected failure", http.MethodGet, "/api/v1/admin/scrapers/threads/config", errors.New("sensitive storage detail"), 500, "INTERNAL_SERVER_ERROR"},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeConfigRepository{config: testConfig(), err: test.err}
			router := newConfigTestRouter(t, repository)
			body, contentType := "", ""
			if test.method == http.MethodPut {
				body, contentType = validReplaceBody(`null`, ``), "application/json"
			}
			recorder := performConfigRequest(t, router, test.method, test.path, body, contentType)

			if recorder.Code != test.status {
				t.Fatalf("expected status %d, got %d: %s", test.status, recorder.Code, recorder.Body.String())
			}
			response := decodeResponseBody(t, recorder)
			apiError := response["error"].(map[string]any)
			if apiError["code"] != test.code {
				t.Fatalf("expected code %s, got %#v", test.code, apiError)
			}
			if apiError["request_id"] != recorder.Header().Get("X-Request-ID") {
				t.Fatal("error envelope did not include the response request ID")
			}
			if strings.Contains(recorder.Body.String(), "sensitive storage detail") {
				t.Fatal("internal error detail leaked to the client")
			}
		})
	}
}

// TestHTTPConstructorsRejectNilDependencies verifies fail-fast composition checks.
func TestHTTPConstructorsRejectNilDependencies(t *testing.T) {
	logger := discardTestLogger()
	service, err := scraperservice.NewConfigService(&fakeConfigRepository{})
	if err != nil {
		t.Fatalf("create config service: %v", err)
	}
	handler, err := scraperhandler.NewConfigHandler(service, logger)
	if err != nil {
		t.Fatalf("create config handler: %v", err)
	}

	if _, err := scraperhandler.NewConfigHandler(nil, logger); err == nil {
		t.Fatal("expected nil service to be rejected")
	}
	if _, err := scraperhandler.NewConfigHandler(service, nil); err == nil {
		t.Fatal("expected nil logger to be rejected")
	}
	if err := scraperrouter.RegisterConfigRoutes(nil, handler); err == nil {
		t.Fatal("expected nil route group to be rejected")
	}

	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	if err := scraperrouter.RegisterConfigRoutes(router.Group("/api/v1/admin/scrapers/:source"), nil); err == nil {
		t.Fatal("expected nil handler to be rejected")
	}
}

// newConfigTestRouter builds the HTTP adapter around the real config service.
func newConfigTestRouter(t *testing.T, repository scraperservice.ConfigRepository) http.Handler {
	t.Helper()

	service, err := scraperservice.NewConfigService(repository)
	if err != nil {
		t.Fatalf("create config service: %v", err)
	}
	handler, err := scraperhandler.NewConfigHandler(service, discardTestLogger())
	if err != nil {
		t.Fatalf("create config handler: %v", err)
	}

	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	router.Use(httpserver.RequestID())
	if err := scraperrouter.RegisterConfigRoutes(router.Group("/api/v1/admin/scrapers/:source"), handler); err != nil {
		t.Fatalf("register config routes: %v", err)
	}
	return router
}

// performConfigRequest sends one request through the Gin adapter.
func performConfigRequest(
	t *testing.T,
	handler http.Handler,
	method string,
	path string,
	body string,
	contentType string,
) *httptest.ResponseRecorder {
	t.Helper()

	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(method, path, strings.NewReader(body))
	if contentType != "" {
		request.Header.Set("Content-Type", contentType)
	}
	handler.ServeHTTP(recorder, request)
	return recorder
}

// decodeResponseBody decodes one JSON response into a test-friendly map.
func decodeResponseBody(t *testing.T, recorder *httptest.ResponseRecorder) map[string]any {
	t.Helper()

	var body map[string]any
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode response body: %v", err)
	}
	return body
}

// validReplaceBody returns a complete replacement body with optional suffix fields.
func validReplaceBody(runtimeOverrides string, suffix string) string {
	return `{"expected_revision":4,"is_enabled":true,` +
		`"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"06:00","interval_minutes":30},` +
		`"runtime_overrides":` + runtimeOverrides + suffix + `}`
}

// testConfig returns a complete persisted config for HTTP tests.
func testConfig() model.ScraperConfig {
	return model.ScraperConfig{
		Source:    model.SourceThreads,
		IsEnabled: true,
		Schedule: model.Schedule{
			IsEnabled:       true,
			Timezone:        "Asia/Ho_Chi_Minh",
			AnchorTime:      "06:00",
			IntervalMinutes: 30,
		},
		RuntimeOverrides: &model.RuntimeOverrides{SeedItemLimit: testPointer(100)},
		Revision:         4,
		CreatedAt:        time.Date(2026, 10, 28, 8, 0, 0, 0, time.FixedZone("ICT", 7*60*60)),
		UpdatedAt:        time.Date(2026, 10, 30, 1, 0, 0, 0, time.UTC),
	}
}

// discardTestLogger returns a structured logger that suppresses test output.
func discardTestLogger() *slog.Logger {
	return slog.New(slog.NewJSONHandler(io.Discard, nil))
}

// testPointer returns a pointer to an independent scalar test value.
func testPointer[T any](value T) *T {
	return &value
}

// TestReplaceScheduleRoute checks that PUT /schedule saves only the schedule and keeps the stored overrides.
func TestReplaceScheduleRoute(t *testing.T) {
	repository := &fakeConfigRepository{config: testConfig()}
	router := newConfigTestRouter(t, repository)

	recorder := performConfigRequest(t, router, http.MethodPut, "/api/v1/admin/scrapers/threads/schedule",
		`{"expected_revision":4,"schedule":{"is_enabled":false,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"02:00","interval_minutes":120,"target_scope":"SEEDS"}}`, "application/json")

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d: %s", recorder.Code, recorder.Body.String())
	}
	replacement := repository.replaceCall.replacement
	if repository.replaceCall.count != 1 || repository.replaceCall.revision != 4 || !replacement.IsEnabled ||
		replacement.RuntimeOverrides == nil || *replacement.RuntimeOverrides.SeedItemLimit != 100 {
		t.Fatalf("schedule save changed parameters: %+v", repository.replaceCall)
	}
	if replacement.Schedule != (model.Schedule{IsEnabled: false, Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "02:00", IntervalMinutes: 120, TargetScope: model.RunTargetsSeeds}) {
		t.Fatalf("unexpected schedule: %+v", replacement.Schedule)
	}
}

// TestReplaceScheduleRouteRejectsBadBodies checks missing fields, unknown fields and stale revisions.
func TestReplaceScheduleRouteRejectsBadBodies(t *testing.T) {
	for _, test := range []struct {
		name, body string
		status     int
	}{
		{"missing revision", `{"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"02:00","interval_minutes":120}}`, http.StatusUnprocessableEntity},
		{"missing schedule", `{"expected_revision":4}`, http.StatusUnprocessableEntity},
		{"parameters are not accepted", `{"expected_revision":4,"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"02:00","interval_minutes":120},"runtime_overrides":null}`, http.StatusUnprocessableEntity},
		{"stale revision", `{"expected_revision":3,"schedule":{"is_enabled":true,"timezone":"Asia/Ho_Chi_Minh","anchor_time":"02:00","interval_minutes":120}}`, http.StatusConflict},
	} {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeConfigRepository{config: testConfig()}
			recorder := performConfigRequest(t, newConfigTestRouter(t, repository), http.MethodPut, "/api/v1/admin/scrapers/threads/schedule", test.body, "application/json")
			if recorder.Code != test.status || repository.replaceCall.count != 0 {
				t.Fatalf("status = %d (want %d), replace calls = %d: %s", recorder.Code, test.status, repository.replaceCall.count, recorder.Body.String())
			}
		})
	}
}
