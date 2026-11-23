package service

import (
	"context"
	"errors"
	"sort"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// memoryResets keeps offset resets in memory.
type memoryResets struct{ items []model.OffsetReset }

func (m *memoryResets) Create(_ context.Context, reset model.OffsetReset) error {
	m.items = append(m.items, reset)
	return nil
}

func (m *memoryResets) Latest(context.Context) (*model.OffsetReset, error) {
	if len(m.items) == 0 {
		return nil, nil
	}
	sorted := append([]model.OffsetReset{}, m.items...)
	sort.Slice(sorted, func(i, j int) bool { return sorted[i].RequestedAt.After(sorted[j].RequestedAt) })
	return &sorted[0], nil
}

func (m *memoryResets) List(context.Context, int64) ([]model.OffsetReset, error) { return m.items, nil }

// withResets enables offset resets on a harness with one raw partition holding offsets 10..50.
func withResets(t *testing.T) (*harness, *memoryResets) {
	t.Helper()
	h := newHarness(t)
	resets := &memoryResets{}
	h.service.options.Resets = resets
	h.worker.marks = []model.Watermark{{Topic: "raw-news", Partition: 0, Low: 10, High: 50}}
	return h, resets
}

// completedIngest stores a completed INGEST run that read raw-news/0 up to end.
func (h *harness) completedIngest(id string, finished time.Time, end int64) {
	h.store.runs[id] = model.PipelineRun{ID: id, Kind: model.KindIngest, Status: model.RunCompleted, FinishedAt: &finished,
		Sealed: &model.Sealed{Offsets: []model.Offset{{Topic: "raw-news", Partition: 0, StartOffset: 0, EndOffset: end}}}}
}

// TestReadFromPrefersNewerReset verifies that a reset made after the last ingest decides where reading starts.
func TestReadFromPrefersNewerReset(t *testing.T) {
	t.Parallel()
	h, _ := withResets(t)
	ctx := context.Background()
	h.completedIngest("ingest-1", h.now.Add(-2*time.Hour), 40)

	h.worker.offsets = []model.PartitionOffset{{Topic: "raw-news", Partition: 0, Offset: 20}}
	at := h.now.Add(-24 * time.Hour)
	preview, err := h.service.PreviewOffsetReset(ctx, model.ResetTargetTime, &at)
	if err != nil {
		t.Fatalf("preview: %v", err)
	}
	if len(preview.Partitions) != 1 || preview.Partitions[0].Before != 40 || preview.Partitions[0].After != 20 || preview.Partitions[0].Delta() != -20 {
		t.Fatalf("unexpected preview %+v", preview.Partitions)
	}
	if h.worker.queries[0] != at.Format(time.RFC3339Nano) {
		t.Fatalf("expected the time to reach the worker, got %q", h.worker.queries[0])
	}
	if _, err := h.service.CreateOffsetReset(ctx, model.ResetTargetTime, &at, "  re-read the outage  "); err != nil {
		t.Fatalf("create: %v", err)
	}
	from, err := h.service.readFrom(ctx)
	if err != nil || len(from) != 1 || from[0].EndOffset != 20 {
		t.Fatalf("expected reading from the reset at 20, got %+v (%v)", from, err)
	}
	summary, err := h.service.Summary(ctx)
	if err != nil || summary.Backlog.Pending != 30 {
		t.Fatalf("expected backlog of 30 after the reset, got %+v (%v)", summary.Backlog, err)
	}

	// An ingest finishing after the reset takes over again.
	h.now = h.now.Add(time.Hour)
	h.completedIngest("ingest-2", h.now, 50)
	from, err = h.service.readFrom(ctx)
	if err != nil || from[0].EndOffset != 50 {
		t.Fatalf("expected reading from the newer ingest at 50, got %+v (%v)", from, err)
	}
}

// TestCreateOffsetResetRules verifies validation, the reason limit and the active-ingest guard.
func TestCreateOffsetResetRules(t *testing.T) {
	t.Parallel()
	h, resets := withResets(t)
	ctx := context.Background()
	h.worker.offsets = []model.PartitionOffset{{Topic: "raw-news", Partition: 0, Offset: 50}}

	future := h.now.Add(time.Hour)
	var validation *model.ValidationError
	if _, err := h.service.PreviewOffsetReset(ctx, model.ResetTargetTime, &future); !errors.As(err, &validation) {
		t.Fatalf("expected a validation error for a future time, got %v", err)
	}
	if _, err := h.service.PreviewOffsetReset(ctx, "yesterday", nil); !errors.As(err, &validation) {
		t.Fatalf("expected a validation error for an unknown target, got %v", err)
	}
	long := string(make([]rune, 501))
	if _, err := h.service.CreateOffsetReset(ctx, model.ResetTargetLatest, nil, long); !errors.As(err, &validation) {
		t.Fatalf("expected a validation error for a long reason, got %v", err)
	}
	h.store.runs["ingest-active"] = model.PipelineRun{ID: "ingest-active", Kind: model.KindIngest, Status: model.RunRunning}
	if _, err := h.service.CreateOffsetReset(ctx, model.ResetTargetLatest, nil, ""); !errors.Is(err, model.ErrIngestActive) {
		t.Fatalf("expected ErrIngestActive, got %v", err)
	}
	delete(h.store.runs, "ingest-active")
	reset, err := h.service.CreateOffsetReset(ctx, model.ResetTargetLatest, nil, "skip backlog")
	if err != nil || reset.ID == "" || reset.Partitions[0].Before != 10 || reset.Partitions[0].After != 50 || len(resets.items) != 1 {
		t.Fatalf("unexpected reset %+v (%v)", reset, err)
	}
	if h.worker.queries[len(h.worker.queries)-1] != model.ResetTargetLatest {
		t.Fatalf("expected the latest position to reach the worker, got %v", h.worker.queries)
	}
}
