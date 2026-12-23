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

// TestWorkerClientOffsetsAt verifies the read-point query, decoding and failure mapping.
func TestWorkerClientOffsetsAt(t *testing.T) {
	var query string
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		query = r.URL.Query().Get("at")
		switch query {
		case "latest":
			_, _ = w.Write([]byte(`{"partitions":[{"topic":"raw-news","partition":0,"offset":9}]}`))
		case "broken":
			_, _ = w.Write([]byte(`{"partitions":[{"topic":"","partition":0,"offset":9}]}`))
		default:
			w.WriteHeader(http.StatusServiceUnavailable)
		}
	}))
	defer server.Close()
	client, err := NewWorkerClient(server.URL, time.Second)
	if err != nil {
		t.Fatalf("client: %v", err)
	}
	offsets, err := client.OffsetsAt(context.Background(), "latest")
	if err != nil || len(offsets) != 1 || offsets[0].Offset != 9 {
		t.Fatalf("offsets = %+v %v", offsets, err)
	}
	if _, err := client.OffsetsAt(context.Background(), "2026-11-01T00:00:00+07:00"); !errors.Is(err, model.ErrWorkerUnavailable) || query != "2026-11-01T00:00:00+07:00" {
		t.Fatalf("expected 503 to map to unavailable with the time passed through, got %v (%q)", err, query)
	}
	if _, err := client.OffsetsAt(context.Background(), "broken"); !errors.Is(err, model.ErrWorkerUnavailable) {
		t.Fatalf("expected invalid offsets to be rejected, got %v", err)
	}
}

// TestWorkerClientModels decodes the language models, a worker without one, and failures.
func TestWorkerClientModels(t *testing.T) {
	body, status := `{"llm":{"decision_provider":"openai_compat","decision_model":"qwen","response_provider":"openai","response_model":"luna"}}`, http.StatusOK
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/internal/models" {
			t.Errorf("path = %s", r.URL.Path)
		}
		w.WriteHeader(status)
		_, _ = w.Write([]byte(body))
	}))
	defer server.Close()
	client, err := NewWorkerClient(server.URL, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	models, err := client.Models(context.Background())
	if err != nil || models == nil || models.DecisionModel != "qwen" || models.ResponseProvider != "openai" {
		t.Fatalf("models = %+v %v", models, err)
	}
	body = `{"llm":null}`
	if models, err := client.Models(context.Background()); err != nil || models != nil {
		t.Fatalf("no LLM = %+v %v", models, err)
	}
	status = http.StatusInternalServerError
	if _, err := client.Models(context.Background()); !errors.Is(err, model.ErrWorkerUnavailable) {
		t.Fatalf("failure = %v", err)
	}
}
