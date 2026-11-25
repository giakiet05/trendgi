package remote

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestLogsReadsAndValidatesPollLines covers the happy path, cursor forwarding and rejected responses.
func TestLogsReadsAndValidatesPollLines(t *testing.T) {
	var query string
	body, status := "", http.StatusOK
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		query = r.URL.Path + "?" + r.URL.RawQuery
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	defer server.Close()
	urls := map[model.Source]string{model.SourceThreads: server.URL, model.SourceTikTok: server.URL, model.SourceYouTube: server.URL, model.SourceNews: server.URL, model.SourceFacebook: server.URL}
	client, err := NewClient(urls, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	body = `{"poll_id":"p1","entries":[{"seq":3,"at":"2026-11-23T10:00:00Z","level":"INFO","logger":"scraper.tiktok","message":"target_started","fields":{"target_id":"u"},"exception":null},` +
		`{"seq":4,"at":"2026-11-23T10:00:01Z","level":"ERROR","logger":"scraper.tiktok","message":"poll_failed","fields":{},"exception":"Traceback"}]}`
	lines, err := client.Logs(context.Background(), model.SourceTikTok, "p1", 2)
	if err != nil || len(lines) != 2 || lines[0].Fields["target_id"] != "u" || *lines[1].Exception != "Traceback" {
		t.Fatalf("unexpected lines %+v %v", lines, err)
	}
	if query != "/internal/polls/p1/logs?after=2&limit=1000" {
		t.Fatalf("unexpected request %s", query)
	}
	for name, bad := range map[string]string{
		"other poll":   `{"poll_id":"p2","entries":[]}`,
		"not ordered":  `{"poll_id":"p1","entries":[{"seq":2,"at":"2026-11-23T10:00:00Z","level":"INFO","message":"x"}]}`,
		"missing time": `{"poll_id":"p1","entries":[{"seq":3,"level":"INFO","message":"x"}]}`,
		"not json":     `<html>`,
	} {
		body = bad
		if _, err := client.Logs(context.Background(), model.SourceTikTok, "p1", 2); !errors.Is(err, model.ErrScraperUnavailable) {
			t.Errorf("%s: expected ErrScraperUnavailable, got %v", name, err)
		}
	}
	body, status = `{"detail":{"code":"POLL_NOT_FOUND"}}`, http.StatusNotFound
	if _, err := client.Logs(context.Background(), model.SourceTikTok, "p1", 0); !errors.Is(err, model.ErrPollNotFound) {
		t.Fatalf("expected ErrPollNotFound, got %v", err)
	}
}
