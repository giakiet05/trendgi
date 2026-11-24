package service

import (
	"context"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// latestStore reports a chosen latest run, so the cache key can change.
type latestStore struct {
	*memoryStore
	latest *model.PipelineRun
}

func (l latestStore) Latest(context.Context) (*model.PipelineRun, error) { return l.latest, nil }

// countingDocuments counts summary aggregations.
type countingDocuments struct {
	noDocuments
	calls int
}

func (c *countingDocuments) Summary(context.Context) (model.Summary, error) {
	c.calls++
	return model.Summary{Observations: int64(c.calls)}, nil
}

// TestSummaryReusesExpensivePartsBriefly aggregates once per 30 s, and again at once when the latest run changes.
func TestSummaryReusesExpensivePartsBriefly(t *testing.T) {
	ctx := context.Background()
	h := newHarness(t)
	docs := &countingDocuments{}
	store := &latestStore{memoryStore: h.store}
	h.service.docs, h.service.runs = docs, store
	for range 3 {
		if _, err := h.service.Summary(ctx); err != nil {
			t.Fatal(err)
		}
	}
	if docs.calls != 1 {
		t.Fatalf("aggregations within the TTL = %d, want 1", docs.calls)
	}
	run := model.NewRun(key(), key(), model.KindIngest, nil, nil, nil, h.now)
	store.latest = &run
	summary, err := h.service.Summary(ctx)
	if err != nil || docs.calls != 2 || summary.Data.Observations != 2 {
		t.Fatalf("a new latest run must refresh the counts: calls=%d %+v %v", docs.calls, summary.Data, err)
	}
	h.now = h.now.Add(31 * time.Second)
	if _, err := h.service.Summary(ctx); err != nil || docs.calls != 3 {
		t.Fatalf("an expired cache must refresh: calls=%d %v", docs.calls, err)
	}
}
