package remote

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

func TestWorkerClientMapsResponses(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/internal/watermarks":
			_, _ = w.Write([]byte(`{"partitions":[{"topic":"raw-news","partition":0,"low":0,"high":5}]}`))
		case "/internal/jobs/busy":
			w.WriteHeader(http.StatusConflict)
			_, _ = w.Write([]byte(`{"error":{"code":"WORKER_BUSY","message":"x"}}`))
		case "/internal/jobs/lost":
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"error":{"code":"JOB_NOT_FOUND","message":"x"}}`))
		case "/internal/jobs/redirect":
			http.Redirect(w, r, "http://example.com", http.StatusFound)
		default:
			w.WriteHeader(http.StatusInternalServerError)
		}
	}))
	defer server.Close()
	client, err := NewWorkerClient(server.URL, time.Second)
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	ctx := context.Background()
	marks, err := client.Watermarks(ctx)
	if err != nil || len(marks) != 1 || marks[0].High != 5 {
		t.Fatalf("watermarks = %+v %v", marks, err)
	}
	if _, err := client.Get(ctx, "busy"); !errors.Is(err, model.ErrWorkerBusy) {
		t.Fatalf("busy: %v", err)
	}
	if _, err := client.Get(ctx, "lost"); !errors.Is(err, model.ErrJobNotFound) {
		t.Fatalf("lost: %v", err)
	}
	if _, err := client.Get(ctx, "redirect"); !errors.Is(err, model.ErrWorkerUnavailable) {
		t.Fatalf("redirects must not be followed: %v", err)
	}
	if _, err := client.Get(ctx, "boom"); !errors.Is(err, model.ErrWorkerUnavailable) {
		t.Fatalf("5xx: %v", err)
	}
	if _, err := NewWorkerClient("ftp://worker", time.Second); err == nil {
		t.Fatal("expected invalid URL error")
	}
}
