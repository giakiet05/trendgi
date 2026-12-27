package scraper

import (
	"context"
	"github.com/giakiet05/thesis/apps/server/internal/config"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// TestModuleRejectsMissingDependencies verifies invalid modules cannot register routes.
func TestModuleRejectsMissingDependencies(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	if _, err := NewModule(nil, logger, config.DefaultScraperConfig(), nil); err == nil {
		t.Fatal("expected nil database to be rejected")
	}
	gin.SetMode(gin.ReleaseMode)
	engine := gin.New()
	api := engine.Group("/api/v1/admin/scrapers")
	var missing *Module
	if err := missing.RegisterRoutes(api); err == nil {
		t.Fatal("expected nil module to be rejected")
	}
	if err := (&Module{}).RegisterRoutes(api); err == nil {
		t.Fatal("expected incomplete module to be rejected")
	}
	if len(engine.Routes()) != 0 {
		t.Fatal("invalid module partially registered endpoints")
	}
}

// TestModuleWiresRoutes verifies lazy composition and registration of all registered endpoints.
// MongoDB is intentionally unreachable; source validation must not access it.
func TestModuleWiresRoutes(t *testing.T) {
	client, err := mongo.Connect(options.Client().ApplyURI("mongodb://127.0.0.1:1"))
	if err != nil {
		t.Fatalf("create lazy MongoDB client: %v", err)
	}
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		if err := client.Disconnect(ctx); err != nil {
			t.Errorf("disconnect test client: %v", err)
		}
	})
	if _, err := NewModule(client.Database("module_test"), nil, config.DefaultScraperConfig(), nil); err == nil {
		t.Fatal("expected nil logger to be rejected")
	}
	module, err := NewModule(client.Database("module_test"), slog.New(slog.NewTextHandler(io.Discard, nil)), config.DefaultScraperConfig(), nil)
	if err != nil {
		t.Fatalf("build scraper module: %v", err)
	}
	if err := module.RegisterRoutes(nil); err == nil {
		t.Fatal("expected nil API group to be rejected")
	}
	gin.SetMode(gin.ReleaseMode)
	engine := gin.New()
	if err := module.RegisterRoutes(engine.Group("/api/v1/admin").Group("/scrapers")); err != nil {
		t.Fatalf("register scraper module: %v", err)
	}
	want := map[string]bool{
		"POST /api/v1/admin/scrapers/runs/:run_id/pause":                       true,
		"POST /api/v1/admin/scrapers/:source/queue/resume":                     true,
		"GET /api/v1/admin/scrapers/:source/queue/settings":                    true,
		"PUT /api/v1/admin/scrapers/:source/queue/settings":                    true,
		"POST /api/v1/admin/scrapers/runs/:run_id/resume":                      true,
		"POST /api/v1/admin/scrapers/runs/:run_id/cancel":                      true,
		"GET /api/v1/admin/scrapers/:source/runtime-config":                    true,
		"GET /api/v1/admin/scrapers":                                           true,
		"POST /api/v1/admin/scrapers/:source/runs/seeds":                       true,
		"POST /api/v1/admin/scrapers/:source/runs/keywords":                    true,
		"POST /api/v1/admin/scrapers/:source/runs":                             true,
		"GET /api/v1/admin/scrapers/runs":                                      true,
		"GET /api/v1/admin/scrapers/runs/daily":                                true,
		"GET /api/v1/admin/scrapers/runs/:run_id":                              true,
		"GET /api/v1/admin/scrapers/:source/config":                            true,
		"PUT /api/v1/admin/scrapers/:source/config":                            true,
		"PUT /api/v1/admin/scrapers/:source/schedule":                          true,
		"GET /api/v1/admin/scrapers/:source/seed-channels":                     true,
		"POST /api/v1/admin/scrapers/:source/seed-channels":                    true,
		"PUT /api/v1/admin/scrapers/:source/seed-channels/:seed_channel_id":    true,
		"DELETE /api/v1/admin/scrapers/:source/seed-channels/:seed_channel_id": true,
		"GET /api/v1/admin/scrapers/:source/keywords":                          true,
		"POST /api/v1/admin/scrapers/:source/keywords":                         true,
		"PUT /api/v1/admin/scrapers/:source/keywords/:keyword_id":              true,
		"POST /api/v1/admin/scrapers/:source/keywords/:keyword_id/archive":     true,
		"POST /api/v1/admin/scrapers/:source/keywords/:keyword_id/restore":     true,
		"DELETE /api/v1/admin/scrapers/:source/keywords/:keyword_id":           true,
	}
	for _, route := range engine.Routes() {
		key := route.Method + " " + route.Path
		if !want[key] {
			t.Fatalf("unexpected route: %s", key)
		}
		delete(want, key)
	}
	if len(want) != 0 {
		t.Fatalf("routes missing after module wiring: %#v", want)
	}
	for _, path := range []string{"/api/v1/admin/scrapers/unknown/config", "/api/v1/admin/scrapers/unknown/seed-channels", "/api/v1/admin/scrapers/unknown/keywords"} {
		recorder := httptest.NewRecorder()
		engine.ServeHTTP(recorder, httptest.NewRequest(http.MethodGet, path, nil))
		if recorder.Code != http.StatusNotFound {
			t.Fatalf("expected wired source validation for %s, got %d", path, recorder.Code)
		}
	}
}
