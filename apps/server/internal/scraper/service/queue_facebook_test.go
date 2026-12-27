package service

import (
	"strconv"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// TestFacebookSeedInterval paces a posting seed by how fast its visible posts are replaced.
func TestFacebookSeedInterval(t *testing.T) {
	tests := map[string]struct {
		source    model.Source
		visible   int64
		rate      float64
		lastPost  time.Duration
		wantHours float64
	}{
		"nine posts at 20 a day":     {model.SourceFacebook, 9, 20, time.Hour, 6.48},
		"six posts at 20 a day":      {model.SourceFacebook, 6, 20, time.Hour, 4.32},
		"lower bound":                {model.SourceFacebook, 9, 100, time.Hour, 2},
		"upper bound":                {model.SourceFacebook, 9, 1, time.Hour, 48},
		"no measurable rate":         {model.SourceFacebook, 2, 0, time.Hour, 48},
		"nothing visible":            {model.SourceFacebook, 0, 20, time.Hour, 12},
		"quiet for a week":           {model.SourceFacebook, 9, 20, 8 * 24 * time.Hour, 12},
		"other sources keep to rate": {model.SourceThreads, 9, 100, time.Hour, 6},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			latest := queueNow.Add(-test.lastPost)
			state := model.CrawlState{Source: test.source, Kind: model.TargetKindSeed, CreatedAt: queueNow.Add(-90 * 24 * time.Hour),
				VisiblePosts: test.visible, PostsPerDay: &test.rate, LatestPublishedAt: &latest}
			if got := seedInterval(defaults(model.SourceFacebook), state, queueNow); got != time.Duration(test.wantHours*float64(time.Hour)).Truncate(time.Minute) {
				t.Fatalf("interval = %s, want %.2f hours", got, test.wantHours)
			}
		})
	}
}

// TestSettlementStoresVisiblePosts reschedules a Facebook seed from the posts its visit saw.
func TestSettlementStoresVisiblePosts(t *testing.T) {
	state := newCrawlState(defaults(model.SourceFacebook), model.SourceFacebook, model.TargetKindSeed, "page", queueNow)
	latest := queueNow.Add(-time.Hour)
	run := model.ScraperRun{ID: "batch", Source: model.SourceFacebook, Status: model.RunCompleted, FinishedAt: &queueNow,
		Input: model.PollInput{Targets: []model.PollTarget{{Kind: model.TargetKindSeed, TargetKey: "page"}}}, TargetResults: []model.TargetResult{
			{Kind: model.TargetKindSeed, Key: "page", State: model.TargetCompleted, ItemCount: 9, PostsPerDay: 40, LatestPublishedAt: &latest}}}
	changed := settleTargets(defaults(model.SourceFacebook), run, map[string]model.CrawlState{state.ID: state}, nil, queueNow)
	if len(changed) != 1 || changed[0].VisiblePosts != 9 {
		t.Fatalf("changed = %+v", changed)
	}
	if wait := changed[0].NextDueAt.Sub(queueNow); wait < 2*time.Hour || wait > 5*time.Hour {
		t.Fatalf("next visit after %s, want about 3h14m", wait)
	}
}

// TestPartialFacebookVisitKeepsThePace ignores the few posts and the guessed rate of a visit that broke off.
func TestPartialFacebookVisitKeepsThePace(t *testing.T) {
	latest, rate := queueNow.Add(-time.Hour), 10.0
	partial := model.TargetResult{Kind: model.TargetKindSeed, State: model.TargetFailed, ItemCount: 2, PostsPerDay: 90, LatestPublishedAt: &latest}
	state := model.CrawlState{Source: model.SourceFacebook, Kind: model.TargetKindSeed, CreatedAt: queueNow, PostsPerDay: &rate, VisiblePosts: 9}
	settleSuccess(defaults(model.SourceFacebook), &state, partial, model.ScraperRun{Queued: true}, false, queueNow)
	if *state.PostsPerDay != 10 || state.VisiblePosts != 9 || !state.NextDueAt.Equal(queueNow.Add(visibleInterval(defaults(model.SourceFacebook), 9, 10))) {
		t.Fatalf("known seed = %+v", state)
	}
	unknown := model.CrawlState{Source: model.SourceFacebook, Kind: model.TargetKindSeed, CreatedAt: queueNow}
	settleSuccess(defaults(model.SourceFacebook), &unknown, partial, model.ScraperRun{Queued: true}, false, queueNow)
	if unknown.VisiblePosts != 0 || !unknown.NextDueAt.Equal(queueNow.Add(6*time.Hour)) {
		t.Fatalf("new seed = %+v", unknown)
	}
}

// TestFacebookBatchesArePaced spaces batches so that a backlog cannot exceed the daily cap, while Threads
// keeps using the lane and other sources are not held back.
func TestFacebookBatchesArePaced(t *testing.T) {
	queue, store := newQueue(t)
	store.capFacebook()
	store.addDue(model.SourceFacebook, 2000, 48*time.Hour)
	crawled := 0
	for now := queueNow; now.Before(queueNow.Add(24 * time.Hour)); now = now.Add(time.Minute) {
		queue.clock(now)
		before := len(store.batches)
		tick(t, queue)
		if len(store.batches) > before {
			crawled += len(store.batches[before].Input.Targets)
			store.finish(now, model.RunCompleted, func(model.PollTarget) (string, string) { return model.TargetCompleted, "" })
		}
	}
	if crawled > facebookTargetsPerDay || crawled < facebookTargetsPerDay*9/10 {
		t.Fatalf("crawled %d targets in a day, cap %d", crawled, facebookTargetsPerDay)
	}
	if state := payForTargets(defaults(model.SourceThreads), model.SourceQueueState{Source: model.SourceThreads}, 25, queueNow); state.NextBatchAt != nil {
		t.Fatalf("threads was capped: %+v", state)
	}
	wait := *store.sources[model.SourceFacebook].NextBatchAt
	store.addDue(model.SourceThreads, 25, time.Hour)
	queue.clock(wait.Add(-time.Minute))
	tick(t, queue)
	if last := store.batches[len(store.batches)-1]; last.Source != model.SourceThreads {
		t.Fatalf("the lane stayed empty while Facebook waited: %s", last.Source)
	}
}

// TestFacebookHasNoCapByDefault starts the next batch as soon as the lane is free.
func TestFacebookHasNoCapByDefault(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceFacebook, 60, time.Hour)
	tick(t, queue)
	store.finish(queueNow, model.RunCompleted, func(model.PollTarget) (string, string) { return model.TargetCompleted, "" })
	tick(t, queue)
	if len(store.batches) != 2 || store.sources[model.SourceFacebook].NextBatchAt != nil {
		t.Fatalf("%d batches, state = %+v", len(store.batches), store.sources[model.SourceFacebook])
	}
}

// TestManualFacebookRunCountsTowardsTheCap charges the targets a manual run tried, at most one day of them.
func TestManualFacebookRunCountsTowardsTheCap(t *testing.T) {
	for name, test := range map[string]struct {
		tried, skipped int
		want           time.Duration
	}{
		"completed":       {facebookTargetsPerDay / 2, 0, 12 * time.Hour},
		"cancelled early": {facebookTargetsPerDay / 12, 360, 2 * time.Hour},
		"larger than cap": {facebookTargetsPerDay + 500, 0, 24 * time.Hour},
	} {
		t.Run(name, func(t *testing.T) {
			queue, store := newQueue(t)
			run := model.ScraperRun{ID: "manual", Source: model.SourceFacebook, Status: model.RunCompleted, RequestedAt: queueNow, FinishedAt: &queueNow}
			for index := range test.tried + test.skipped {
				state := model.TargetFailed
				if index >= test.tried {
					state = model.TargetNotAttempted
				}
				run.TargetResults = append(run.TargetResults, model.TargetResult{Kind: model.TargetKindSeed, Key: "gone", State: state})
			}
			store.finished = append(store.finished, run)
			store.capFacebook()
			store.addDue(model.SourceFacebook, 30, time.Hour)
			tick(t, queue)
			if len(store.batches) != 0 {
				t.Fatal("a batch started right after the manual run")
			}
			if next := store.sources[model.SourceFacebook].NextBatchAt; next == nil || !next.Equal(queueNow.Add(test.want)) {
				t.Fatalf("next batch at %v, want %s later", next, test.want)
			}
			if shown := status(t, queue, store, model.SourceFacebook); shown.NextBatchAt == nil || !shown.NextBatchAt.Equal(queueNow.Add(test.want)) {
				t.Fatalf("status = %+v", shown)
			}
			queue.clock(queueNow.Add(test.want))
			tick(t, queue)
			if len(store.batches) != 1 {
				t.Fatal("the queue did not go on after the manual run was paid for")
			}
		})
	}
}

// TestLateSeedsGoByTheirOwnPace lets a busy seed pass quiet ones that have waited longer.
func TestLateSeedsGoByTheirOwnPace(t *testing.T) {
	busy := model.CrawlState{IntervalHours: 3, NextDueAt: queueNow.Add(-2 * time.Hour)}
	quiet := model.CrawlState{IntervalHours: 48, NextDueAt: queueNow.Add(-10 * time.Hour)}
	starved := model.CrawlState{IntervalHours: 48, NextDueAt: queueNow.Add(-40 * time.Hour)}
	if late := lateness(defaults(model.SourceFacebook), busy, queueNow); late <= lateness(defaults(model.SourceFacebook), quiet, queueNow) || late >= lateness(defaults(model.SourceFacebook), starved, queueNow) {
		t.Fatalf("lateness = %.2f, %.2f, %.2f", late, lateness(defaults(model.SourceFacebook), quiet, queueNow), lateness(defaults(model.SourceFacebook), starved, queueNow))
	}
}

// TestFacebookBlocksSlowDownWithoutStopping rests for the same time after each block, stretches the gap between
// the batches of a capped source and returns to the normal pace after clean batches, without waiting for an admin.
func TestFacebookBlocksSlowDownWithoutStopping(t *testing.T) {
	state := model.SourceQueueState{Source: model.SourceFacebook}
	settle := func(id int, status model.RunStatus, code string) {
		run := model.ScraperRun{ID: strconv.Itoa(id), Source: model.SourceFacebook, Status: status, StartedAt: &queueNow}
		if code != "" {
			run.TargetResults = []model.TargetResult{{Kind: model.TargetKindSeed, State: model.TargetFailed, ErrorCode: &code}}
		}
		state = settleSource(cappedFacebook(), state, run, time.Time{}, queueNow)
	}
	gap := func() time.Duration {
		paid := state
		paid.NextBatchAt = nil
		return payForTargets(cappedFacebook(), paid, 25, queueNow).NextBatchAt.Sub(queueNow)
	}
	normal := 25 * 24 * time.Hour / time.Duration(facebookTargetsPerDay)
	if gap() != normal {
		t.Fatalf("normal gap = %v", gap())
	}
	for index, want := range []time.Duration{2 * normal, 4 * normal, 4 * normal} {
		settle(index, model.RunFailed, "FACEBOOK_THROTTLED")
		if state.StoppedAt != nil || state.PausedUntil.Sub(queueNow) != 15*time.Minute || gap() != want {
			t.Fatalf("block %d: state = %+v, gap = %v", index+1, state, gap())
		}
	}
	settle(10, model.RunCompleted, "PAGE_NOT_SERVED")
	if state.PausedUntil != nil || gap() >= 4*normal || gap() <= 3*normal {
		t.Fatalf("after one clean batch: state = %+v, gap = %v", state, gap())
	}
	for id := range 20 {
		settle(20+id, model.RunCompleted, "")
	}
	if gap() != normal {
		t.Fatalf("after recovery: gap = %v", gap())
	}
	if full := payForTargets(cappedFacebook(), model.SourceQueueState{Source: model.SourceFacebook, PaceFactor: 4}, facebookTargetsPerDay, queueNow); full.NextBatchAt.Sub(queueNow) != 24*time.Hour {
		t.Fatalf("a large manual run blocks the queue for %v", full.NextBatchAt.Sub(queueNow))
	}
}
