package service

import (
	"context"
	"errors"
	"log/slog"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// status reads the queue status of a source using its stored test configuration.
func status(t *testing.T, queue *QueueService, store *queueStore, source model.Source) *model.QueueStatus {
	t.Helper()
	for _, cfg := range store.configs {
		if cfg.Source == source {
			got, err := queue.Status(context.Background(), cfg)
			if err != nil {
				t.Fatal(err)
			}
			return got
		}
	}
	t.Fatalf("no configuration for %s", source)
	return nil
}

// TestStatusStates covers every state an admin can see.
func TestStatusStates(t *testing.T) {
	later, earlier := queueNow.Add(time.Hour), queueNow.Add(-time.Hour)
	threadsRun := model.ScraperRun{ID: "t", Source: model.SourceThreads, Status: model.RunRunning}
	tests := map[string]struct {
		setup      func(*queueStore)
		state      model.QueueState
		waitingFor model.Source
		next       *time.Time
	}{
		"nothing to crawl": {setup: func(*queueStore) {}, state: model.QueueIdle},
		"ready":            {setup: func(q *queueStore) { q.addDue(model.SourceFacebook, 1, time.Hour) }, state: model.QueueWaiting, next: &queueNow},
		"lane taken": {setup: func(q *queueStore) {
			q.addDue(model.SourceFacebook, 1, time.Hour)
			q.active = []model.ScraperRun{threadsRun}
		}, state: model.QueueWaiting, waitingFor: model.SourceThreads, next: &queueNow},
		"running": {setup: func(q *queueStore) {
			q.active = []model.ScraperRun{{ID: "f", Source: model.SourceFacebook, Status: model.RunRunning}}
		}, state: model.QueueRunning},
		"paused": {setup: func(q *queueStore) {
			q.addDue(model.SourceFacebook, 1, time.Hour)
			q.sources[model.SourceFacebook] = model.SourceQueueState{Source: model.SourceFacebook, PausedUntil: &later}
		}, state: model.QueuePaused, next: &later},
		"pause over": {setup: func(q *queueStore) {
			q.addDue(model.SourceFacebook, 1, time.Hour)
			q.sources[model.SourceFacebook] = model.SourceQueueState{Source: model.SourceFacebook, PausedUntil: &earlier}
		}, state: model.QueueWaiting, next: &queueNow},
		"stopped": {setup: func(q *queueStore) {
			q.sources[model.SourceFacebook] = model.SourceQueueState{Source: model.SourceFacebook, StoppedAt: &later, StopReason: "AUTH_REQUIRED"}
		}, state: model.QueueStopped},
		"switched off": {setup: func(q *queueStore) {
			q.addDue(model.SourceFacebook, 1, time.Hour)
			q.configs[0].Schedule.IsEnabled = false
		}, state: model.QueueOff},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			queue, store := newQueue(t)
			test.setup(store)
			before := len(store.states)
			got := status(t, queue, store, model.SourceFacebook)
			if got.State != test.state || got.WaitingFor != test.waitingFor {
				t.Fatalf("status = %+v", got)
			}
			if (got.NextBatchAt == nil) != (test.next == nil) || test.next != nil && !got.NextBatchAt.Equal(*test.next) {
				t.Fatalf("next = %v, want %v", got.NextBatchAt, test.next)
			}
			if len(store.states) != before || len(store.batches) != 0 {
				t.Fatal("reading the status changed the queue")
			}
		})
	}
}

// TestStatusCountsTargets counts due, recently crawled and failing targets, and ignores removed ones.
func TestStatusCountsTargets(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceTikTok, 3, time.Minute)
	recent := queueNow.Add(-time.Hour)
	id := model.CrawlStateID(model.SourceTikTok, model.TargetKindSeed, "tiktok-000")
	crawled := store.states[id]
	crawled.LastAttemptAt, crawled.NextDueAt, crawled.ConsecutiveFailures = &recent, queueNow.Add(time.Hour), 1
	store.states[id] = crawled
	removed := newCrawlState(model.SourceTikTok, model.TargetKindSeed, "removed", queueNow.Add(-48*time.Hour))
	store.states[removed.ID] = removed
	store.keywords[model.SourceTikTok] = []model.ScraperKeyword{{Query: "new"}}
	got := status(t, queue, store, model.SourceTikTok)
	if got.Seeds != (model.QueueTargetCounts{Active: 3, Due: 2, CrawledLastDay: 1, Failing: 1}) {
		t.Fatalf("seeds = %+v", got.Seeds)
	}
	if got.Keywords != (model.QueueTargetCounts{Active: 1, Due: 1}) || got.TargetDelaySeconds != tiktokStartDelay {
		t.Fatalf("keywords = %+v, delay = %v", got.Keywords, got.TargetDelaySeconds)
	}
}

// TestNextBatchAtMatchesSelectBatch checks the estimate against the policy that starts batches.
func TestNextBatchAtMatchesSelectBatch(t *testing.T) {
	tests := map[string]struct {
		count int
		first time.Duration
		step  time.Duration
		want  time.Duration
	}{
		"few targets wait for the gathering time": {count: 2, first: time.Hour, step: 3 * time.Hour, want: time.Hour + queueBatchWait},
		"a full batch starts at once":             {count: queueBatchSize, first: time.Hour, want: time.Hour},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			targets, states := map[string]model.PollTarget{}, map[string]model.CrawlState{}
			for index := range test.count {
				state := newCrawlState(model.SourceYouTube, model.TargetKindSeed, string(rune('a'+index)), queueNow)
				state.NextDueAt = queueNow.Add(test.first + time.Duration(index)*test.step)
				states[state.ID], targets[state.ID] = state, model.PollTarget{Kind: state.Kind, TargetKey: state.Key}
			}
			got := nextBatchAt(model.SourceYouTube, targets, states, nil, searchLimits{}, defaultBatchRule, queueNow)
			if got == nil || !got.Equal(queueNow.Add(test.want)) {
				t.Fatalf("next = %v, want %v", got, queueNow.Add(test.want))
			}
			if selectBatch(model.SourceYouTube, targets, states, nil, searchLimits{}, defaultBatchRule, *got) == nil || selectBatch(model.SourceYouTube, targets, states, nil, searchLimits{}, defaultBatchRule, got.Add(-time.Second)) != nil {
				t.Fatal("the estimate is not the first moment a batch starts")
			}
		})
	}
	// TikTok searches one keyword a day, so a due keyword waits for the last search to be a day old.
	searched := queueNow.Add(-20 * time.Hour)
	old := newCrawlState(model.SourceTikTok, model.TargetKindKeyword, "old", queueNow)
	old.LastAttemptAt, old.NextDueAt = &searched, queueNow.Add(48*time.Hour)
	due := newCrawlState(model.SourceTikTok, model.TargetKindKeyword, "due", queueNow.Add(-time.Hour))
	got := nextBatchAt(model.SourceTikTok, map[string]model.PollTarget{due.ID: {Kind: due.Kind, Query: due.Key}},
		map[string]model.CrawlState{old.ID: old, due.ID: due}, nil, searchLimits{}, defaultBatchRule, queueNow)
	if got == nil || got.Before(queueNow.Add(4*time.Hour)) || got.After(queueNow.Add(4*time.Hour+queueBatchWait)) {
		t.Fatalf("keyword quota: next = %v", got)
	}
}

// TestResume lets a stopped source start again and rejects sources outside the queue.
func TestResume(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceTikTok, 1, time.Hour)
	store.sources[model.SourceTikTok] = model.SourceQueueState{Source: model.SourceTikTok, StoppedAt: &queueNow, StopReason: "BLOCKED_REPEATEDLY", BlockedRuns: 3}
	if got := status(t, queue, store, model.SourceTikTok); got.State != model.QueueStopped || got.StopReason != "BLOCKED_REPEATEDLY" {
		t.Fatalf("before = %+v", got)
	}
	if err := queue.Resume(context.Background(), model.SourceTikTok); err != nil {
		t.Fatal(err)
	}
	tick(t, queue)
	if len(store.batches) != 1 {
		t.Fatalf("batches = %d after resuming", len(store.batches))
	}
	var invalid *model.ValidationError
	if err := queue.Resume(context.Background(), model.SourceNews); !errors.As(err, &invalid) {
		t.Fatalf("news = %v, want a validation error", err)
	}
	if err := queue.Resume(context.Background(), "unknown"); !errors.Is(err, model.ErrScraperNotFound) {
		t.Fatalf("unknown = %v", err)
	}
	if got, err := queue.Status(context.Background(), model.ScraperConfig{Source: model.SourceNews}); err != nil || got != nil {
		t.Fatalf("news status = %+v, %v", got, err)
	}
}

// summaryQueue reports a fixed next batch for every source except News.
type summaryQueue struct{ err error }

func (q summaryQueue) Status(_ context.Context, cfg model.ScraperConfig) (*model.QueueStatus, error) {
	if q.err != nil {
		return nil, q.err
	}
	return &model.QueueStatus{State: model.QueueIdle, NextBatchAt: &queueNow}, nil
}

// TestSummaryShowsTheQueue replaces the schedule slot with the queue's next batch and reports read errors.
func TestSummaryShowsTheQueue(t *testing.T) {
	service, err := NewSummaryService(summaryConfigs{}, summaryRuns{}, summaryProbes{}, slog.New(slog.DiscardHandler))
	if err != nil {
		t.Fatal(err)
	}
	items, err := service.WithQueue(summaryQueue{}).List(context.Background())
	if err != nil || items[0].Queue == nil || !items[0].NextRunAt.Equal(queueNow) || items[3].Queue != nil {
		t.Fatalf("items = %+v, %v", items, err)
	}
	if _, err := service.WithQueue(summaryQueue{err: model.ErrDatabaseUnavailable}).List(context.Background()); !errors.Is(err, model.ErrDatabaseUnavailable) {
		t.Fatalf("err = %v", err)
	}
}
