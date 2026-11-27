package httpserver

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

// TestDevOnly verifies that dev-only routes answer 403 in production mode and pass in dev mode.
func TestDevOnly(t *testing.T) {
	t.Parallel()

	for _, tc := range []struct {
		name    string
		devMode bool
		status  int
	}{{"production", false, http.StatusForbidden}, {"dev", true, http.StatusNoContent}} {
		t.Run(tc.name, func(t *testing.T) {
			t.Parallel()
			router := gin.New()
			router.GET("/x", DevOnly(tc.devMode), func(c *gin.Context) { c.Status(http.StatusNoContent) })
			recorder := httptest.NewRecorder()
			router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/x", nil))
			if recorder.Code != tc.status {
				t.Fatalf("expected %d, got %d", tc.status, recorder.Code)
			}
			if !tc.devMode {
				var body struct {
					Error struct {
						Code string `json:"code"`
					} `json:"error"`
				}
				if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
					t.Fatalf("decode error body: %v", err)
				}
				if body.Error.Code != string(ErrorCodeDevModeRequired) {
					t.Fatalf("expected %s, got %q", ErrorCodeDevModeRequired, body.Error.Code)
				}
			}
		})
	}
}

// TestSystemInfo verifies that the system info endpoint returns the mode and version.
func TestSystemInfo(t *testing.T) {
	t.Parallel()

	router := gin.New()
	RegisterSystemRoutes(router.Group("/system"), SystemInfo{Mode: "dev", Version: "v0.8.0"})
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, "/system/info", nil))
	var body struct {
		Data SystemInfo `json:"data"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil {
		t.Fatalf("decode body: %v", err)
	}
	if recorder.Code != http.StatusOK || body.Data.Mode != "dev" || body.Data.Version != "v0.8.0" {
		t.Fatalf("unexpected response %d %s", recorder.Code, recorder.Body.String())
	}
}
