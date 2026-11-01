package remote

import (
	"context"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestReadinessClassification checks bounded status parsing and private error isolation.
func TestReadinessClassification(t *testing.T) {
	for _, test := range []struct {
		name    string
		status  int
		body    string
		want    model.ServiceStatus
		failure bool
	}{
		{"ready", 200, `{"status":"ready","service":"news-scraper"}`, model.ServiceReady, false},
		{"not ready", 503, `{"status":"not_ready","reason":"private details"}`, model.ServiceNotReady, false},
		{"malformed", 200, `{`, model.ServiceUnreachable, true},
		{"unexpected", 200, `{"status":"alive"}`, model.ServiceUnreachable, true},
		{"oversized", 200, strings.Repeat("x", 4097), model.ServiceUnreachable, true},
		{"redirect", 307, `{}`, model.ServiceUnreachable, true},
	} {
		t.Run(test.name, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path != "/readyz" {
					t.Error("wrong probe path")
				}
				w.WriteHeader(test.status)
				if _, err := w.Write([]byte(test.body)); err != nil {
					t.Error(err)
				}
			}))
			defer server.Close()
			client := testClient(t, server.URL)
			status, err := client.Readiness(context.Background(), model.SourceNews)
			if status != test.want || (err != nil) != test.failure {
				t.Fatalf("got %s %v", status, err)
			}
		})
	}
}
