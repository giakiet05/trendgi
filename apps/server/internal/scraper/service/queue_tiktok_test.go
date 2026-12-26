package service

import (
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestTikTokPaceChangesOnlyTikTok checks that batch size and gathering time apply to TikTok alone.
func TestTikTokPaceChangesOnlyTikTok(t *testing.T) {
	queue, store := newQueue(t)
	queue.WithTikTokPace(TikTokPace{BatchSize: 50, BatchWait: time.Hour})
	store.addDue(model.SourceTikTok, 60, 2*time.Hour)
	store.addDue(model.SourceYouTube, 60, 2*time.Hour)
	tick(t, queue)
	sizes := map[model.Source]int{}
	for _, run := range store.batches {
		sizes[run.Source] = len(run.Input.Targets)
	}
	if sizes[model.SourceTikTok] != 50 || sizes[model.SourceYouTube] != queueBatchSize {
		t.Fatalf("batch sizes = %v", sizes)
	}
}

// TestTikTokBatchWaitGathersTargets starts a partly filled batch only after the configured time, and the
// status page promises the same moment.
func TestTikTokBatchWaitGathersTargets(t *testing.T) {
	queue, store := newQueue(t)
	queue.WithTikTokPace(TikTokPace{BatchWait: time.Hour})
	store.addDue(model.SourceTikTok, 5, 0)
	queue.clock(queueNow.Add(59 * time.Minute))
	tick(t, queue)
	if len(store.batches) != 0 {
		t.Fatalf("started too early: %v", store.batches)
	}
	if next := status(t, queue, store, model.SourceTikTok).NextBatchAt; next == nil || !next.Equal(queueNow.Add(time.Hour)) {
		t.Fatalf("next batch = %v", next)
	}
	queue.clock(queueNow.Add(time.Hour))
	tick(t, queue)
	if len(store.batches) != 1 || len(store.batches[0].Input.Targets) != 5 {
		t.Fatalf("batches = %v", store.batches)
	}
}

// TestTikTokTargetDelay sends the pinned pause when one is set and the adaptive pause otherwise.
func TestTikTokTargetDelay(t *testing.T) {
	for name, test := range map[string]struct {
		pinned time.Duration
		want   float64
	}{
		"adaptive": {want: 30},
		"pinned":   {pinned: 50 * time.Second, want: 50},
	} {
		t.Run(name, func(t *testing.T) {
			queue, store := newQueue(t)
			queue.WithTikTokPace(TikTokPace{TargetDelay: test.pinned})
			store.sources[model.SourceTikTok] = model.SourceQueueState{Source: model.SourceTikTok, TargetDelaySeconds: 30}
			store.addDue(model.SourceTikTok, 30, time.Hour)
			tick(t, queue)
			if len(store.batches) != 1 {
				t.Fatalf("batches = %d", len(store.batches))
			}
			options := store.batches[0].Input.Options
			if got := (*options.TargetDelayMinSeconds + *options.TargetDelayMaxSeconds) / 2; got < test.want-0.01 || got > test.want+0.01 {
				t.Fatalf("average delay = %v, want %v", got, test.want)
			}
			if got := status(t, queue, store, model.SourceTikTok).TargetDelaySeconds; got != test.want {
				t.Fatalf("status delay = %v, want %v", got, test.want)
			}
		})
	}
}
