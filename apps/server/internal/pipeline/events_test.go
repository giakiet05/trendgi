package pipeline

import (
	"context"
	"io"
	"log/slog"
	"sync"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/events"
	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// recorder keeps published events.
type recorder struct {
	mu     sync.Mutex
	events []events.Event
}

func (r *recorder) Publish(event events.Event) {
	r.mu.Lock()
	r.events = append(r.events, event)
	r.mu.Unlock()
}
func (r *recorder) all() []events.Event {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]events.Event{}, r.events...)
}

// fakeActive lists fixed active runs; fakeLines returns the latest line per run, changed by the test.
type fakeActive struct{ ids []string }
type fakeLines struct {
	mu     sync.Mutex
	latest map[string]string
}

func (f fakeActive) ListActive(context.Context) ([]model.PipelineRun, error) {
	runs := make([]model.PipelineRun, len(f.ids))
	for i, id := range f.ids {
		runs[i] = model.PipelineRun{ID: id}
	}
	return runs, nil
}

func (f *fakeLines) LatestLineID(_ context.Context, id string) (string, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.latest[id], nil
}

func (f *fakeLines) set(id, line string) { f.mu.Lock(); f.latest[id] = line; f.mu.Unlock() }

// TestWatchRunLogsAnnouncesNewLinesOnly publishes run.log when an active run's newest line changes.
func TestWatchRunLogsAnnouncesNewLinesOnly(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	lines := &fakeLines{latest: map[string]string{"r1": "a", "r2": ""}}
	published := &recorder{}
	go watchRunLogs(ctx, fakeActive{ids: []string{"r1", "r2"}}, lines, published, slog.New(slog.NewTextHandler(io.Discard, nil)), 10*time.Millisecond)
	waitFor := func(n int) {
		t.Helper()
		deadline := time.Now().Add(2 * time.Second)
		for len(published.all()) < n && time.Now().Before(deadline) {
			time.Sleep(5 * time.Millisecond)
		}
	}
	waitFor(1)
	time.Sleep(50 * time.Millisecond)
	if got := published.all(); len(got) != 1 || got[0] != (events.Event{Type: events.TypeRunLog, ID: "r1", Source: "pipeline"}) {
		t.Fatalf("first checks = %+v (unchanged lines and runs without lines must stay quiet)", got)
	}
	lines.set("r2", "x")
	waitFor(2)
	if got := published.all(); len(got) != 2 || got[1].ID != "r2" {
		t.Fatalf("a new line of r2 must be announced once: %+v", got)
	}
}
