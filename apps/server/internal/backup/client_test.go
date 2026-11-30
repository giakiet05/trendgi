package backup

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/backupwire"
)

func TestClientMapsWorkerErrors(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/internal/jobs/missing":
			w.WriteHeader(http.StatusNotFound)
			_, _ = w.Write([]byte(`{"error":{"code":"JOB_NOT_FOUND","message":"job not found"}}`))
		case "/internal/jobs":
			w.WriteHeader(http.StatusConflict)
			_, _ = w.Write([]byte(`{"error":{"code":"WORKER_BUSY","message":"busy"}}`))
		case "/internal/jobs/ok":
			_, _ = w.Write([]byte(`{"id":"ok","command_id":"ok","status":"RUNNING","steps":[]}`))
		default:
			w.WriteHeader(http.StatusInternalServerError)
		}
	}))
	defer server.Close()
	client, err := NewClient(server.URL, time.Second)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	if _, err := client.Get(ctx, "missing"); !errors.Is(err, ErrJobNotFound) {
		t.Fatalf("missing: %v", err)
	}
	if _, err := client.Submit(ctx, backupwire.Command{CommandID: "x"}); !errors.Is(err, ErrWorkerBusy) {
		t.Fatalf("busy: %v", err)
	}
	if job, err := client.Get(ctx, "ok"); err != nil || job.Status != "RUNNING" {
		t.Fatalf("ok: %+v %v", job, err)
	}
	if _, err := client.Backups(ctx); !errors.Is(err, ErrWorkerUnavailable) {
		t.Fatalf("500: %v", err)
	}
	if _, err := NewClient("ftp://backup", time.Second); err == nil {
		t.Fatal("ftp URL accepted")
	}
}
