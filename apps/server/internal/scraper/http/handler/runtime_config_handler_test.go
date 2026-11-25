package handler_test

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/handler"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/http/router"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/remote"
	"github.com/giakiet05/thesis/apps/server/internal/scraper/service"
	"github.com/gin-gonic/gin"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// TestRuntimeConfigHTTP exercises public router, handler, service, and private HTTP.
func TestRuntimeConfigHTTP(t *testing.T) {
	private := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/internal/runtime-config" {
			t.Error("wrong private route")
		}
		if _, err := w.Write([]byte(`{"source":"news","defaults":{"request_timeout_seconds":20,"worker_count":8,"item_limit_per_feed":0}}`)); err != nil {
			t.Error(err)
		}
	}))
	defer private.Close()
	urls := map[model.Source]string{}
	for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube, model.SourceNews, model.SourceFacebook} {
		urls[source] = private.URL
	}
	client, err := remote.NewClient(urls, 1000000000)
	if err != nil {
		t.Fatal(err)
	}
	s, err := service.NewRuntimeConfigService(client)
	if err != nil {
		t.Fatal(err)
	}
	h, err := handler.NewRuntimeConfigHandler(s, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	if _, err := handler.NewRuntimeConfigHandler(nil, nil); err == nil {
		t.Fatal("accepted missing dependencies")
	}
	gin.SetMode(gin.ReleaseMode)
	engine := gin.New()
	if err := router.RegisterRuntimeConfigRoutes(engine.Group("/api/v1/admin/scrapers/:source"), h); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		path, body string
		status     int
	}{
		{"/api/v1/admin/scrapers/news/runtime-config", "", 200},
		{"/api/v1/admin/scrapers/news/runtime-config?unknown=1", "", 400},
		{"/api/v1/admin/scrapers/news/runtime-config", "{}", 400},
		{"/api/v1/admin/scrapers/invalid/runtime-config", "", 404},
		{"/api/v1/admin/scrapers/threads/runtime-config", "", 503},
	} {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("GET", test.path, strings.NewReader(test.body)).WithContext(context.Background())
		engine.ServeHTTP(w, r)
		if w.Code != test.status {
			t.Fatalf("%s: %d %s", test.path, w.Code, w.Body.String())
		}
		if test.status == 200 && w.Header().Get("Cache-Control") != "no-store" {
			t.Fatal("runtime defaults must not be cached")
		}
		if test.status == 200 && (!strings.Contains(w.Body.String(), `"item_limit_per_feed":0`) || !strings.Contains(w.Body.String(), `"observed_at"`)) {
			t.Fatalf("bad wire shape: %s", w.Body.String())
		}
	}
	if err := router.RegisterRuntimeConfigRoutes(nil, h); err == nil {
		t.Fatal("accepted nil group")
	}
}
