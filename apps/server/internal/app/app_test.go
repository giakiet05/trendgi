package app

import (
	"context"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"testing"
	"time"
)

// TestRunStopsWhenContextIsCanceled verifies graceful server shutdown.
func TestRunStopsWhenContextIsCanceled(t *testing.T) {
	t.Parallel()

	application := &Application{
		logger: testLogger(),
		server: &http.Server{
			Addr:    "127.0.0.1:0",
			Handler: http.NewServeMux(),
		},
		shutdownTimeout: time.Second,
	}

	ctx, cancel := context.WithCancel(context.Background())
	cancel()

	if err := application.Run(ctx); err != nil {
		t.Fatalf("run application after cancellation: %v", err)
	}
}

// TestRunReturnsListenerError verifies that startup failures reach the caller.
func TestRunReturnsListenerError(t *testing.T) {
	t.Parallel()

	application := &Application{
		logger: testLogger(),
		server: &http.Server{
			Addr:    "127.0.0.1:invalid",
			Handler: http.NewServeMux(),
		},
		shutdownTimeout: time.Second,
	}

	err := application.Run(context.Background())
	if err == nil {
		t.Fatal("expected listener error")
	}
	if !strings.Contains(err.Error(), "serve HTTP") {
		t.Fatalf("expected wrapped listener error, got %q", err)
	}
}

// testLogger returns a logger that discards test output.
func testLogger() *slog.Logger {
	return slog.New(slog.NewTextHandler(io.Discard, nil))
}
