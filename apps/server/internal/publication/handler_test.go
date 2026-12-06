package publication

import (
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

// newTestRouter mounts both route groups over a service backed by store, without auth.
func newTestRouter(t *testing.T, store Store) *gin.Engine {
	t.Helper()
	gin.SetMode(gin.TestMode)
	handler, err := NewHandler(newTestService(t, store), slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	router := gin.New()
	handler.RegisterAdminRoutes(router.Group("/api/v1/admin/publication"))
	handler.RegisterPublicRoutes(router.Group("/api/public/v1"))
	return router
}

// call performs one request and returns the recorder.
func call(router *gin.Engine, method, path, body string) *httptest.ResponseRecorder {
	request := httptest.NewRequest(method, path, strings.NewReader(body))
	if body != "" {
		request.Header.Set("Content-Type", "application/json")
	}
	recorder := httptest.NewRecorder()
	router.ServeHTTP(recorder, request)
	return recorder
}

func TestPublicRoutes(t *testing.T) {
	router := newTestRouter(t, newFixture())
	cases := []struct {
		path string
		want int
	}{
		{"/api/public/v1/rankings/hot", http.StatusOK},
		{"/api/public/v1/rankings/hot?source=tiktok&domain=DRAMA", http.StatusOK},
		{"/api/public/v1/rankings/hot?source=tik%20tok", http.StatusBadRequest},
		{"/api/public/v1/rankings/rising", http.StatusNotFound},
		{"/api/public/v1/topics/bbbb2222", http.StatusOK},
		{"/api/public/v1/topics/cccc3333", http.StatusOK},
		{"/api/public/v1/topics/dddd4444", http.StatusNotFound},
		{"/api/public/v1/archive?month=2026-12&page=1", http.StatusOK},
		{"/api/public/v1/archive?month=2026-13", http.StatusBadRequest},
		{"/api/public/v1/archive?page=0", http.StatusBadRequest},
		{"/api/public/v1/days/2026-12-05", http.StatusOK},
		{"/api/public/v1/days/05-12-2026", http.StatusBadRequest},
		{"/api/public/v1/sitemap", http.StatusOK},
		{"/api/public/v1/stats/today", http.StatusOK},
	}
	for _, tc := range cases {
		recorder := call(router, http.MethodGet, tc.path, "")
		if recorder.Code != tc.want {
			t.Errorf("GET %s = %d, want %d: %s", tc.path, recorder.Code, tc.want, recorder.Body.String())
		}
		if recorder.Code == http.StatusOK && recorder.Header().Get("Cache-Control") != "public, max-age=60" {
			t.Errorf("GET %s has Cache-Control %q", tc.path, recorder.Header().Get("Cache-Control"))
		}
	}
	recorder := call(router, http.MethodGet, "/api/public/v1/topics/bbbb2222", "")
	var body struct {
		Success bool        `json:"success"`
		Data    PublicTopic `json:"data"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &body); err != nil || !body.Success || body.Data.Name != "Mưa lớn gây ngập TP.HCM" {
		t.Fatalf("topic body = %+v, %v", body, err)
	}
}

func TestAdminRoutes(t *testing.T) {
	store := newFixture()
	router := newTestRouter(t, store)
	risky := store.topics[2].ID
	cases := []struct {
		method, path, body string
		want               int
	}{
		{http.MethodGet, "/api/v1/admin/publication/topics?view=pending", "", http.StatusOK},
		{http.MethodGet, "/api/v1/admin/publication/topics?view=everything", "", http.StatusBadRequest},
		{http.MethodGet, "/api/v1/admin/publication/summary", "", http.StatusOK},
		{http.MethodGet, "/api/v1/admin/publication/topics/" + risky, "", http.StatusOK},
		{http.MethodGet, "/api/v1/admin/publication/topics/missing", "", http.StatusNotFound},
		{http.MethodGet, "/api/v1/admin/publication/rules", "", http.StatusOK},
		{http.MethodPut, "/api/v1/admin/publication/rules", `{"high_risk":"SOMETIMES"}`, http.StatusBadRequest},
		{http.MethodPut, "/api/v1/admin/publication/rules", `{"high_risk":`, http.StatusBadRequest},
		{http.MethodPut, "/api/v1/admin/publication/rules", `{"high_risk":"HIDE","archive_enabled":false,"channel_name_min_followers":1000}`, http.StatusOK},
		{http.MethodPost, "/api/v1/admin/publication/topics/" + risky + "/hide", "", http.StatusBadRequest},
		{http.MethodPost, "/api/v1/admin/publication/topics/" + risky + "/hide", `{"reason":"Chưa kiểm chứng"}`, http.StatusOK},
		{http.MethodPost, "/api/v1/admin/publication/topics/" + risky + "/restore", "", http.StatusOK},
		{http.MethodPost, "/api/v1/admin/publication/topics/missing/approve", "", http.StatusNotFound},
	}
	for _, tc := range cases {
		recorder := call(router, tc.method, tc.path, tc.body)
		if recorder.Code != tc.want {
			t.Errorf("%s %s = %d, want %d: %s", tc.method, tc.path, recorder.Code, tc.want, recorder.Body.String())
		}
	}
	if store.rules.ArchiveEnabled || store.rules.HighRisk != HighRiskHide || store.rules.UpdatedAt.IsZero() {
		t.Fatalf("saved rules = %+v", store.rules)
	}
}

func TestStorageFailureIs503(t *testing.T) {
	store := newFixture()
	store.failWith = ErrDatabaseUnavailable
	router := newTestRouter(t, store)
	if recorder := call(router, http.MethodGet, "/api/public/v1/rankings/hot", ""); recorder.Code != http.StatusServiceUnavailable {
		t.Fatalf("status = %d", recorder.Code)
	}
}
