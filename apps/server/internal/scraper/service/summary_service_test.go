package service

import (
	"bytes"
	"context"
	"errors"
	"io"
	"log/slog"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// summaryConfigs supplies immutable fixtures safe for concurrent source lookups.
type summaryConfigs struct{ err error }

// FindBySource leaves News unconfigured and returns the requested fixture otherwise.
func (r summaryConfigs) FindBySource(_ context.Context, source model.Source) (model.ScraperConfig, error) {
	if r.err != nil {
		return model.ScraperConfig{}, r.err
	}
	if source == model.SourceNews {
		return model.ScraperConfig{}, model.ErrScraperNotFound
	}
	return model.ScraperConfig{Source: source, IsEnabled: true, Revision: 2}, nil
}

// summaryRuns supplies last-run metadata independently from readiness.
type summaryRuns struct{ err error }

// List verifies each source query requests precisely the newest run.
func (r summaryRuns) List(_ context.Context, query model.RunListOptions) (model.RunPage, error) {
	if r.err != nil {
		return model.RunPage{}, r.err
	}
	if query.Source == nil || query.PageSize != 1 || query.Sort != "requested_at" || !query.Descending {
		return model.RunPage{}, errors.New("invalid summary run query")
	}
	if *query.Source == model.SourceNews {
		return model.RunPage{Items: []model.ScraperRun{{Source: model.SourceNews, Status: model.RunCompleted}}}, nil
	}
	return model.RunPage{Items: []model.ScraperRun{}}, nil
}

// summaryProbes uses a barrier to prove probes for all sources execute concurrently.
type summaryProbes struct {
	started chan model.Source
	release <-chan struct{}
}

// Readiness returns ready, not-ready, and unreachable fixtures without blocking peers.
func (p summaryProbes) Readiness(ctx context.Context, source model.Source) (model.ServiceStatus, error) {
	if p.started != nil {
		p.started <- source
		select {
		case <-p.release:
		case <-ctx.Done():
			return model.ServiceUnreachable, ctx.Err()
		}
	}
	if source == model.SourceTikTok {
		return model.ServiceNotReady, nil
	}
	if source == model.SourceYouTube {
		return model.ServiceUnreachable, model.ErrScraperUnavailable
	}
	return model.ServiceReady, nil
}

// TestSummaryParallelAndMissingConfig covers partial probe failure and stable ordering.
func TestSummaryParallelAndMissingConfig(t *testing.T) {
	started, release := make(chan model.Source, 5), make(chan struct{})
	s, err := NewSummaryService(summaryConfigs{}, summaryRuns{}, summaryProbes{started: started, release: release}, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	type outcome struct {
		items []model.ScraperSummary
		err   error
	}
	result := make(chan outcome, 1)
	go func() { items, err := s.List(ctx); result <- outcome{items, err} }()
	for range 5 {
		select {
		case <-started:
		case <-ctx.Done():
			t.Fatal("source probes were not concurrent")
		}
	}
	close(release)
	got := <-result
	if got.err != nil || len(got.items) != 5 {
		t.Fatalf("summary failed: %#v %v", got.items, got.err)
	}
	if got.items[0].Source != model.SourceThreads || got.items[0].ServiceStatus != model.ServiceReady || got.items[1].ServiceStatus != model.ServiceNotReady || got.items[2].ServiceStatus != model.ServiceUnreachable {
		t.Fatalf("status isolation: %#v", got.items)
	}
	if got.items[3].Config != nil || got.items[3].LastRun == nil || got.items[3].LastRun.Status != model.RunCompleted {
		t.Fatal("missing config erased source or run history")
	}
}

// TestSummaryDependencyErrors preserves database and cancellation identities.
func TestSummaryDependencyErrors(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	if _, err := NewSummaryService(nil, nil, nil, logger); err == nil {
		t.Fatal("accepted missing dependencies")
	}
	for _, test := range []struct {
		configs summaryConfigs
		runs    summaryRuns
	}{{configs: summaryConfigs{err: model.ErrDatabaseUnavailable}}, {runs: summaryRuns{err: model.ErrDatabaseUnavailable}}} {
		s, err := NewSummaryService(test.configs, test.runs, summaryProbes{}, logger)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := s.List(context.Background()); !errors.Is(err, model.ErrDatabaseUnavailable) {
			t.Fatal(err)
		}
	}
	s, err := NewSummaryService(summaryConfigs{}, summaryRuns{}, summaryProbes{}, logger)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := s.List(ctx); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
}

// TestNextScheduledRun reports the next slot only for an enabled source with an enabled schedule.
func TestNextScheduledRun(t *testing.T) {
	now := time.Date(2026, 11, 24, 10, 0, 0, 0, time.UTC) // 17:00 in Asia/Ho_Chi_Minh
	cfg := model.ScraperConfig{IsEnabled: true, Schedule: model.Schedule{IsEnabled: true, Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "00:00", IntervalMinutes: 360}}
	next := nextScheduledRun(cfg, now)
	if next == nil || !next.Equal(time.Date(2026, 11, 24, 11, 0, 0, 0, time.UTC)) {
		t.Fatalf("next = %v, want 18:00 local", next)
	}
	cfg.Schedule.IsEnabled = false
	if nextScheduledRun(cfg, now) != nil {
		t.Fatal("a disabled schedule has no next run")
	}
	cfg.Schedule.IsEnabled, cfg.IsEnabled = true, false
	if nextScheduledRun(cfg, now) != nil {
		t.Fatal("a disabled source has no next run")
	}
}

// TestSummaryCanceledDoesNotWarn ensures client cancellation does not spam readiness warning logs.
func TestSummaryCanceledDoesNotWarn(t *testing.T) {
	var logs bytes.Buffer
	logger := slog.New(slog.NewTextHandler(&logs, nil))
	started, release := make(chan model.Source, 5), make(chan struct{})
	s, err := NewSummaryService(summaryConfigs{}, summaryRuns{}, summaryProbes{started: started, release: release}, logger)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := s.List(ctx); !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v, want context.Canceled", err)
	}
	if strings.Contains(logs.String(), "scraper readiness probe failed") {
		t.Fatalf("unexpected warning log on context cancellation: %s", logs.String())
	}
}

// TestSummaryCachesReadiness verifies repeated List calls reuse cached readiness within the TTL.
func TestSummaryCachesReadiness(t *testing.T) {
	logger := slog.New(slog.NewTextHandler(io.Discard, nil))
	var calls atomic.Int64
	probe := countingProbes{fn: func(ctx context.Context, source model.Source) (model.ServiceStatus, error) {
		calls.Add(1)
		return model.ServiceReady, nil
	}}
	s, err := NewSummaryService(summaryConfigs{}, summaryRuns{}, probe, logger)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := s.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if _, err := s.List(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := int(calls.Load()); got != len(model.Sources()) {
		t.Fatalf("expected %d readiness calls (cached on second List), got %d", len(model.Sources()), got)
	}
}

type countingProbes struct {
	fn func(context.Context, model.Source) (model.ServiceStatus, error)
}

func (c countingProbes) Readiness(ctx context.Context, source model.Source) (model.ServiceStatus, error) {
	return c.fn(ctx, source)
}
