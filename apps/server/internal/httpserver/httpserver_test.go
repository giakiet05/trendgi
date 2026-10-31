package httpserver

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

// staticReadinessChecker provides deterministic readiness behavior for tests.
type staticReadinessChecker struct {
	name string
	err  error
}

// Name returns the test dependency name.
func (c staticReadinessChecker) Name() string {
	return c.name
}

// Check returns the configured readiness result.
func (c staticReadinessChecker) Check(_ context.Context) error {
	return c.err
}

// TestHealthProbe verifies the public liveness response.
func TestHealthProbe(t *testing.T) {
	router := newTestRouter(t, nil)
	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)

	router.ServeHTTP(recorder, request)

	if recorder.Code != http.StatusOK {
		t.Fatalf("expected status 200, got %d", recorder.Code)
	}
	if body := recorder.Body.String(); !strings.Contains(body, `"status":"alive"`) {
		t.Fatalf("expected alive response, got %s", body)
	}
}

// TestReadyProbeReturnsUnavailable verifies failed dependency handling.
func TestReadyProbeReturnsUnavailable(t *testing.T) {
	router := newTestRouter(t, []ReadinessChecker{
		staticReadinessChecker{name: "mongodb", err: errors.New("unavailable")},
	})
	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodGet, "/readyz", nil)

	router.ServeHTTP(recorder, request)

	if recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("expected status 503, got %d", recorder.Code)
	}
	if body := recorder.Body.String(); !strings.Contains(body, `"status":"not_ready"`) {
		t.Fatalf("expected not-ready response, got %s", body)
	}
}

// TestRequestIDPreservesValidHeader verifies caller-provided correlation IDs.
func TestRequestIDPreservesValidHeader(t *testing.T) {
	router := newTestRouter(t, nil)
	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	request.Header.Set("X-Request-ID", "req-test")

	router.ServeHTTP(recorder, request)

	if requestID := recorder.Header().Get("X-Request-ID"); requestID != "req-test" {
		t.Fatalf("expected preserved request ID, got %q", requestID)
	}
}

// TestRequestIDGeneratesMissingHeader verifies server-side request ID generation.
func TestRequestIDGeneratesMissingHeader(t *testing.T) {
	router := newTestRouter(t, nil)
	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)

	router.ServeHTTP(recorder, request)

	requestID := recorder.Header().Get("X-Request-ID")
	if !strings.HasPrefix(requestID, "req_") {
		t.Fatalf("expected generated request ID, got %q", requestID)
	}
}

// TestRecoveryReturnsSanitizedEnvelope verifies panic recovery without leakage.
func TestRecoveryReturnsSanitizedEnvelope(t *testing.T) {
	gin.SetMode(gin.ReleaseMode)
	router := gin.New()
	router.Use(Recovery(discardLogger()), RequestID())
	router.GET("/panic", func(_ *gin.Context) {
		panic("sensitive internal value")
	})

	recorder := httptest.NewRecorder()
	request := httptest.NewRequest(http.MethodGet, "/panic", nil)
	router.ServeHTTP(recorder, request)

	if recorder.Code != http.StatusInternalServerError {
		t.Fatalf("expected status 500, got %d", recorder.Code)
	}
	body := recorder.Body.String()
	if !strings.Contains(body, `"code":"INTERNAL_SERVER_ERROR"`) {
		t.Fatalf("expected internal error envelope, got %s", body)
	}
	if strings.Contains(body, "sensitive internal value") {
		t.Fatalf("panic value leaked in response: %s", body)
	}
}

// newTestRouter builds the production router with deterministic test dependencies.
func newTestRouter(t *testing.T, checks []ReadinessChecker) http.Handler {
	t.Helper()

	router, err := NewRouter(Dependencies{
		Logger:           discardLogger(),
		ReadinessTimeout: time.Second,
		ReadinessChecks:  checks,
	})
	if err != nil {
		t.Fatalf("build test router: %v", err)
	}

	return router
}

// discardLogger returns a structured logger that suppresses test output.
func discardLogger() *slog.Logger {
	return slog.New(slog.NewJSONHandler(io.Discard, nil))
}
