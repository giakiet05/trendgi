package remote

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestRuntimeDefaults checks all sources and rejects invalid or overbroad responses.
func TestRuntimeDefaults(t *testing.T) {
	for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube, model.SourceNews, model.SourceFacebook} {
		t.Run(string(source), func(t *testing.T) {
			defaults := map[string]any{}
			for _, field := range runtimeFields(source) {
				defaults[field] = 10
				if field == "download_images" || field == "fetch_transcript" || field == "fetch_comments" {
					defaults[field] = false
				}
			}
			if source == model.SourceNews {
				defaults["item_limit_per_feed"] = 0
			}
			status := 200
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.Method != "GET" || r.URL.Path != "/internal/runtime-config" {
					t.Error("wrong runtime request")
				}
				w.WriteHeader(status)
				if err := json.NewEncoder(w).Encode(map[string]any{"source": source, "defaults": defaults}); err != nil {
					t.Error(err)
				}
			}))
			defer server.Close()
			client := testClient(t, server.URL)
			got, err := client.RuntimeDefaults(context.Background(), source)
			if err != nil || len(got) != len(defaults) {
				t.Fatalf("read defaults: %#v %v", got, err)
			}
			if source != model.SourceNews {
				for _, invalid := range []any{nil, 0, "false"} {
					defaults["download_images"] = invalid
					if _, err := client.RuntimeDefaults(context.Background(), source); !errors.Is(err, model.ErrScraperUnavailable) {
						t.Fatalf("accepted invalid collection boolean %v: %v", invalid, err)
					}
				}
				defaults["download_images"] = false
			}
			for _, invalid := range []any{nil, -1, "10", true, 1.5} {
				field := runtimeFields(source)[0]
				if source == model.SourceNews {
					field = "worker_count"
				}
				defaults[field] = invalid
				if _, err := client.RuntimeDefaults(context.Background(), source); !errors.Is(err, model.ErrScraperUnavailable) {
					t.Fatalf("accepted invalid value %v: %v", invalid, err)
				}
				defaults[field] = 10
			}
			defaults["api_key"] = "not-forwarded"
			if _, err := client.RuntimeDefaults(context.Background(), source); !errors.Is(err, model.ErrScraperUnavailable) {
				t.Fatal("accepted extra configuration")
			}
			delete(defaults, "api_key")
			delete(defaults, runtimeFields(source)[0])
			if _, err := client.RuntimeDefaults(context.Background(), source); !errors.Is(err, model.ErrScraperUnavailable) {
				t.Fatal("accepted missing defaults")
			}
			status = 503
			if _, err := client.RuntimeDefaults(context.Background(), source); !errors.Is(err, model.ErrScraperUnavailable) {
				t.Fatal("accepted unavailable scraper")
			}
		})
	}
}

// TestRuntimeDefaultsMalformed verifies bounded bodies and caller cancellation.
func TestRuntimeDefaultsMalformed(t *testing.T) {
	for _, body := range []string{`<html>bad gateway</html>`, strings.Repeat("x", 4097), `{"source":"threads","defaults":{}}`, `{} {}`} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if _, err := w.Write([]byte(body)); err != nil {
				t.Error(err)
			}
		}))
		client := testClient(t, server.URL)
		if _, err := client.RuntimeDefaults(context.Background(), model.SourceNews); !errors.Is(err, model.ErrScraperUnavailable) {
			t.Error("accepted invalid response")
		}
		server.Close()
	}
	client := testClient(t, "http://127.0.0.1:1")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := client.RuntimeDefaults(ctx, model.SourceNews); !errors.Is(err, context.Canceled) {
		t.Fatalf("lost cancellation: %v", err)
	}
}
