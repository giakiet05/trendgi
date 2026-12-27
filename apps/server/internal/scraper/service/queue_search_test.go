package service

import (
	"context"
	"fmt"
	"slices"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// clock moves the queue to a point in time.
func (s *QueueService) clock(at time.Time) { s.now = func() time.Time { return at } }

// addKeywords registers count due keywords created the given time ago.
func (q *queueStore) addKeywords(source model.Source, count int, age time.Duration) {
	for index := range count {
		query := fmt.Sprintf("query-%03d", index)
		q.keywords[source] = append(q.keywords[source], model.ScraperKeyword{Source: source, Query: query, CreatedAt: queueNow.Add(-age)})
		state := newCrawlState(defaults(source), source, model.TargetKindKeyword, query, queueNow.Add(-age))
		state.NextDueAt = queueNow.Add(-time.Hour)
		q.states[state.ID] = state
	}
}

// finish ends the latest batch at the given time; outcome decides every target's state and error code.
func (q *queueStore) finish(at time.Time, status model.RunStatus, outcome func(model.PollTarget) (string, string)) model.ScraperRun {
	run := q.batches[len(q.batches)-1]
	run.Status, run.FinishedAt = status, &at
	for _, target := range run.Input.Targets {
		state, code := outcome(target)
		result := model.TargetResult{Kind: target.Kind, Key: target.Key(), State: state, LatestPublishedAt: &at}
		if code != "" {
			result.ErrorCode = &code
		}
		run.TargetResults = append(run.TargetResults, result)
	}
	q.active, q.finished = nil, append(q.finished, run)
	return run
}

// kinds counts the seeds and keywords of a run.
func kinds(run model.ScraperRun) (seeds, keywords int) {
	for _, target := range run.Input.Targets {
		if target.Kind == model.TargetKindKeyword {
			keywords++
		} else {
			seeds++
		}
	}
	return seeds, keywords
}

// blockKeywords answers every keyword with a rate limit and collects every seed.
func blockKeywords(target model.PollTarget) (string, string) {
	if target.Kind == model.TargetKindKeyword {
		return model.TargetFailed, "RATE_LIMITED"
	}
	return model.TargetCompleted, ""
}

// TestBlockedSearchesLeaveSeedsRunning rests keywords after a 429 while the next seed batch starts at once.
func TestBlockedSearchesLeaveSeedsRunning(t *testing.T) {
	for _, status := range []model.RunStatus{model.RunCompleted, model.RunFailed} {
		t.Run(string(status), func(t *testing.T) {
			queue, store := newQueue(t)
			store.addDue(model.SourceYouTube, 100, time.Hour)
			store.addKeywords(model.SourceYouTube, 20, 30*24*time.Hour)
			tick(t, queue)
			if seeds, keywords := kinds(store.batches[0]); seeds != 20 || keywords != 5 {
				t.Fatalf("first batch = %d seeds, %d keywords", seeds, keywords)
			}
			store.finish(queueNow, status, blockKeywords)
			tick(t, queue)
			if len(store.batches) != 2 {
				t.Fatal("seeds stopped with the keywords")
			}
			if seeds, keywords := kinds(store.batches[1]); seeds != queueDefaults.BatchSize || keywords != 0 {
				t.Fatalf("second batch = %d seeds, %d keywords", seeds, keywords)
			}
			source := store.sources[model.SourceYouTube]
			if source.PausedUntil != nil || source.FailedRuns != 0 || source.StoppedAt != nil || !source.KeywordsPausedUntil.Equal(queueNow.Add(queueDefaults.BlockedPause)) {
				t.Fatalf("source = %+v", source)
			}
			store.finish(queueNow, model.RunCompleted, blockKeywords)
			queue.clock(queueNow.Add(queueDefaults.BlockedPause))
			tick(t, queue)
			if _, keywords := kinds(store.batches[2]); keywords != 5 {
				t.Fatalf("keywords after the pause = %d", keywords)
			}
			if first, again := store.batches[0].Input.Targets[0].Query, store.batches[2].Input.Targets; slices.ContainsFunc(again, func(target model.PollTarget) bool { return target.Query == first }) {
				t.Fatalf("the refused keyword %q went first again", first)
			}
		})
	}
}

// TestKeywordOnlyBatchBlocked covers the batch that used to pause the whole source for 45 minutes.
func TestKeywordOnlyBatchBlocked(t *testing.T) {
	queue, store := newQueue(t)
	store.addKeywords(model.SourceYouTube, 5, 30*24*time.Hour)
	tick(t, queue)
	store.finish(queueNow, model.RunFailed, func(target model.PollTarget) (string, string) {
		if target.Query == "query-000" {
			return model.TargetFailed, "RATE_LIMITED"
		}
		return model.TargetNotAttempted, ""
	})
	store.addDue(model.SourceYouTube, 3, time.Hour)
	tick(t, queue)
	if len(store.batches) != 2 {
		t.Fatal("seeds waited for blocked keywords")
	}
	if seeds, keywords := kinds(store.batches[1]); seeds != 3 || keywords != 0 {
		t.Fatalf("batch = %d seeds, %d keywords", seeds, keywords)
	}
}

// TestOnlySearchBlocked separates refused searches from failures of the whole source.
func TestOnlySearchBlocked(t *testing.T) {
	const seed, keyword = model.TargetKindSeed, model.TargetKindKeyword
	tests := map[string]struct {
		source model.Source
		status model.RunStatus
		codes  [][2]string // kind, error code
		want   bool
	}{
		"youtube search limited":      {model.SourceYouTube, model.RunFailed, [][2]string{{keyword, "RATE_LIMITED"}}, true},
		"search quota used up":        {model.SourceYouTube, model.RunFailed, [][2]string{{keyword, "QUOTA_EXCEEDED"}}, true},
		"facebook search page":        {model.SourceFacebook, model.RunCompleted, [][2]string{{keyword, "SEARCH_BLOCKED"}, {seed, "CONTENT_UNAVAILABLE"}}, true},
		"facebook refused a post":     {model.SourceFacebook, model.RunFailed, [][2]string{{keyword, "FACEBOOK_THROTTLED"}}, false},
		"a seed was limited too":      {model.SourceYouTube, model.RunCompleted, [][2]string{{keyword, "RATE_LIMITED"}, {seed, "RATE_LIMITED"}}, false},
		"seeds failed as well":        {model.SourceYouTube, model.RunFailed, [][2]string{{keyword, "RATE_LIMITED"}, {seed, "REQUEST_FAILED"}}, false},
		"account needs its owner":     {model.SourceFacebook, model.RunFailed, [][2]string{{keyword, "CHALLENGE_REQUIRED"}}, false},
		"keyword failed on its own":   {model.SourceYouTube, model.RunFailed, [][2]string{{keyword, "TARGET_TIMEOUT"}}, false},
		"nothing reported":            {model.SourceYouTube, model.RunUnknown, nil, false},
		"only seeds were limited":     {model.SourceYouTube, model.RunFailed, [][2]string{{seed, "RATE_LIMITED"}}, false},
		"tiktok search shows nothing": {model.SourceTikTok, model.RunCompleted, [][2]string{{keyword, "SEARCH_RESULTS_UNVERIFIED"}, {seed, "CONTENT_UNAVAILABLE"}}, true},
		"tiktok challenge on search":  {model.SourceTikTok, model.RunCompleted, [][2]string{{keyword, "CHALLENGE_REQUIRED"}}, true},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			run := model.ScraperRun{ID: "1", Source: test.source, Status: test.status, StartedAt: &queueNow}
			for _, code := range test.codes {
				run.TargetResults = append(run.TargetResults, model.TargetResult{Kind: code[0], State: model.TargetFailed, ErrorCode: &code[1]})
			}
			if got := onlySearchBlocked(run); got != test.want {
				t.Fatalf("only search blocked = %v", got)
			}
			state := settleSource(defaults(test.source), model.SourceQueueState{Source: test.source}, run, time.Time{}, queueNow)
			if (state.KeywordsPausedUntil != nil) != test.want || test.want && (state.PausedUntil != nil || state.StoppedAt != nil) {
				t.Fatalf("state = %+v", state)
			}
		})
	}
}

// TestSettleSearches backs off, never rests past the quota reset and recovers with a successful search.
func TestSettleSearches(t *testing.T) {
	code := "RATE_LIMITED"
	blocked := model.ScraperRun{Status: model.RunFailed, TargetResults: []model.TargetResult{{Kind: model.TargetKindKeyword, State: model.TargetFailed, ErrorCode: &code}}}
	var state model.SourceQueueState
	for _, want := range []time.Duration{45 * time.Minute, 90 * time.Minute, 3 * time.Hour, 6 * time.Hour, 6 * time.Hour} {
		if state = settleSearches(defaults(model.SourceYouTube), state, blocked, time.Time{}, queueNow); state.KeywordsPausedUntil.Sub(queueNow) != want {
			t.Fatalf("pause = %v, want %v", state.KeywordsPausedUntil.Sub(queueNow), want)
		}
	}
	reset := queueNow.Add(time.Hour)
	if capped := settleSearches(defaults(model.SourceYouTube), state, blocked, reset, queueNow); !capped.KeywordsPausedUntil.Equal(reset) {
		t.Fatalf("pause ends %v, quota resets %v", capped.KeywordsPausedUntil, reset)
	}
	seedsOnly := model.ScraperRun{Status: model.RunCompleted, TargetResults: []model.TargetResult{{Kind: model.TargetKindSeed, State: model.TargetCompleted}}}
	if same := settleSearches(defaults(model.SourceYouTube), state, seedsOnly, time.Time{}, queueNow); same != state {
		t.Fatalf("a seed batch changed the keyword pause: %+v", same)
	}
	seedsOnly.TargetResults[0].Kind = model.TargetKindKeyword
	if free := settleSearches(defaults(model.SourceYouTube), state, seedsOnly, time.Time{}, queueNow); free.KeywordsPausedUntil != nil || free.BlockedSearchRuns != 0 {
		t.Fatalf("a successful search kept the pause: %+v", free)
	}
}

// TestSearchDay follows midnight in Los Angeles through both daylight saving changes.
func TestSearchDay(t *testing.T) {
	zone, err := time.LoadLocation(youtubeSearchZone)
	if err != nil {
		t.Fatal(err)
	}
	tests := map[string]struct{ now, start, end string }{
		"winter, before the reset": {"2026-12-26T07:59:59Z", "2026-12-25T08:00:00Z", "2026-12-26T08:00:00Z"},
		"winter, at the reset":     {"2026-12-26T08:00:00Z", "2026-12-26T08:00:00Z", "2026-12-27T08:00:00Z"},
		"summer":                   {"2027-07-01T06:59:00Z", "2027-06-30T07:00:00Z", "2027-07-01T07:00:00Z"},
		"clocks go forward":        {"2027-03-14T12:00:00Z", "2027-03-14T08:00:00Z", "2027-03-15T07:00:00Z"},
		"clocks go back":           {"2027-11-07T12:00:00Z", "2027-11-07T07:00:00Z", "2027-11-08T08:00:00Z"},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			now, err := time.Parse(time.RFC3339, test.now)
			if err != nil {
				t.Fatal(err)
			}
			start, end := searchDay(now, zone)
			if start.Format(time.RFC3339) != test.start || end.Format(time.RFC3339) != test.end {
				t.Fatalf("day = %s to %s", start.Format(time.RFC3339), end.Format(time.RFC3339))
			}
		})
	}
}

// TestSearchesUsed counts tried keywords, and all keywords of a run that died without outcomes.
func TestSearchesUsed(t *testing.T) {
	keyword, seed := model.PollTarget{Kind: model.TargetKindKeyword}, model.PollTarget{Kind: model.TargetKindSeed}
	runs := []model.ScraperRun{
		{TargetResults: []model.TargetResult{{Kind: model.TargetKindKeyword, State: model.TargetCompleted}, {Kind: model.TargetKindKeyword, State: model.TargetFailed},
			{Kind: model.TargetKindKeyword, State: model.TargetNotAttempted}, {Kind: model.TargetKindSeed, State: model.TargetCompleted}}},
		{StartedAt: &queueNow, Input: model.PollInput{Targets: []model.PollTarget{keyword, keyword, keyword, seed}}},
		{Input: model.PollInput{Targets: []model.PollTarget{keyword}}},
	}
	if got := searchesUsed(runs); got != 5 {
		t.Fatalf("searches = %d", got)
	}
}

// TestYouTubeSearchBudget stops at the budget, keeps seeds going and continues after the quota resets.
func TestYouTubeSearchBudget(t *testing.T) {
	queue, store := newQueue(t)
	store.addKeywords(model.SourceYouTube, 200, 30*24*time.Hour)
	complete := func(model.PollTarget) (string, string) { return model.TargetCompleted, "" }
	// A manual run earlier in the quota day counts too, one from the day before does not.
	morning, yesterday := queueNow.Add(-time.Hour), queueNow.Add(-48*time.Hour)
	manual := model.ScraperRun{ID: "manual", Source: model.SourceYouTube, Status: model.RunCompleted, FinishedAt: &morning, QueueSettledAt: &morning}
	for range 13 {
		manual.TargetResults = append(manual.TargetResults, model.TargetResult{Kind: model.TargetKindKeyword, State: model.TargetCompleted})
	}
	old := manual
	old.ID, old.FinishedAt = "old", &yesterday
	store.finished = append(store.finished, manual, old)
	searches := 0
	for range 60 {
		started := len(store.batches)
		tick(t, queue)
		if len(store.batches) == started {
			break
		}
		_, keywords := kinds(store.batches[started])
		searches += keywords
		store.finish(queueNow, model.RunCompleted, complete)
	}
	if searches != queueDefaults.SearchesPerDay-13 {
		t.Fatalf("searches = %d after 13 manual ones", searches)
	}
	got := status(t, queue, store, model.SourceYouTube)
	_, reset := searchDay(queueNow, queue.searchZone)
	if got.SearchesUsed != queueDefaults.SearchesPerDay || got.SearchBudget != queueDefaults.SearchesPerDay || !got.SearchResetAt.Equal(reset) || got.Keywords.Due == 0 {
		t.Fatalf("status = %+v", got)
	}
	if got.State != model.QueueIdle || got.NextBatchAt == nil || !got.NextBatchAt.Equal(reset) {
		t.Fatalf("next batch = %v, state %s, want the reset %v", got.NextBatchAt, got.State, reset)
	}
	store.addDue(model.SourceYouTube, 30, time.Hour)
	tick(t, queue)
	if seeds, keywords := kinds(store.batches[len(store.batches)-1]); seeds != queueDefaults.BatchSize || keywords != 0 {
		t.Fatalf("batch without budget = %d seeds, %d keywords", seeds, keywords)
	}
	store.finish(queueNow, model.RunCompleted, complete)
	queue.clock(reset)
	tick(t, queue)
	if _, keywords := kinds(store.batches[len(store.batches)-1]); keywords != queueDefaults.KeywordsPerBatch {
		t.Fatalf("keywords after the reset = %d", keywords)
	}
}

// TestKeywordIntervals rests YouTube keywords until about 15 new videos are expected, hot ones a day at most.
func TestKeywordIntervals(t *testing.T) {
	tests := map[string]struct {
		source  model.Source
		lastDay float64
		items   int64
		hot     bool
		want    time.Duration
	}{
		"nothing found":            {source: model.SourceYouTube, want: 72 * time.Hour},
		"slow":                     {source: model.SourceYouTube, lastDay: 5, items: 8, want: 72 * time.Hour},
		"steady":                   {source: model.SourceYouTube, lastDay: 7, items: 30, want: 48 * time.Hour},
		"quiet day after a burst":  {source: model.SourceYouTube, items: 42, want: 48 * time.Hour},
		"hot but slow":             {source: model.SourceYouTube, hot: true, want: 24 * time.Hour},
		"daily":                    {source: model.SourceYouTube, lastDay: 15, items: 50, want: 24 * time.Hour},
		"busy":                     {source: model.SourceYouTube, lastDay: 30, items: 50, want: 12 * time.Hour},
		"a page fills within days": {source: model.SourceYouTube, lastDay: 50, items: 50, hot: true, want: 6 * time.Hour},
		"tiktok":                   {source: model.SourceTikTok, lastDay: 50, items: 50, want: 6 * time.Hour},
		"threads":                  {source: model.SourceThreads, hot: true, want: 6 * time.Hour},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			state := newCrawlState(defaults(test.source), test.source, model.TargetKindKeyword, "q", queueNow)
			run := model.ScraperRun{ID: "r", Source: test.source, Status: model.RunCompleted, Queued: true}
			settleSuccess(defaults(model.SourceYouTube), &state, model.TargetResult{PostsPerDay: test.lastDay, ItemCount: test.items}, run, test.hot, queueNow)
			if got := state.NextDueAt.Sub(queueNow); got != test.want {
				t.Fatalf("interval = %v", got)
			}
		})
	}
	if got := keywordInterval(defaults(model.SourceYouTube), model.CrawlState{Source: model.SourceYouTube}, false); got != 24*time.Hour {
		t.Fatalf("keyword that never succeeded = %v", got)
	}
}

// TestKeywordIsHot covers new, reactivated and recently useful keywords.
func TestKeywordIsHot(t *testing.T) {
	at := func(ago time.Duration) *time.Time { value := queueNow.Add(-ago); return &value }
	month := *at(30 * 24 * time.Hour)
	tests := map[string]struct {
		keyword model.ScraperKeyword
		want    bool
	}{
		"new":          {model.ScraperKeyword{CreatedAt: *at(71 * time.Hour)}, true},
		"old":          {model.ScraperKeyword{CreatedAt: month}, false},
		"reactivated":  {model.ScraperKeyword{CreatedAt: month, ActivatedAt: at(time.Hour)}, true},
		"recent hit":   {model.ScraperKeyword{CreatedAt: month, LastHitAt: at(47 * time.Hour)}, true},
		"old hit only": {model.ScraperKeyword{CreatedAt: month, LastHitAt: at(49 * time.Hour)}, false},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			if got := keywordIsHot(defaults(model.SourceYouTube), test.keyword, queueNow); got != test.want {
				t.Fatalf("hot = %v", got)
			}
		})
	}
}

// TestHotKeywordsGoFirst orders a batch by heat before due time.
func TestHotKeywordsGoFirst(t *testing.T) {
	queue, store := newQueue(t)
	store.addKeywords(model.SourceYouTube, 20, 30*24*time.Hour)
	hit := queueNow.Add(-time.Hour)
	store.keywords[model.SourceYouTube][19].LastHitAt = &hit
	tick(t, queue)
	if first := store.batches[0].Input.Targets[0].Query; first != "query-019" {
		t.Fatalf("first keyword = %s", first)
	}
}

// TestPullHotKeywords brings a rotating keyword forward once its topic gained items.
func TestPullHotKeywords(t *testing.T) {
	searched := queueNow.Add(-20 * time.Hour)
	state := newCrawlState(defaults(model.SourceYouTube), model.SourceYouTube, model.TargetKindKeyword, "q", queueNow)
	state.LastAttemptAt, state.UpdatedAt, state.NextDueAt = &searched, searched, searched.Add(72*time.Hour)
	due := func(state model.CrawlState, hot bool) time.Duration {
		states := map[string]model.CrawlState{state.ID: state}
		pullHotKeywords(defaults(model.SourceYouTube), states, map[string]bool{state.ID: hot, "youtube:KEYWORD:unknown": true})
		return states[state.ID].NextDueAt.Sub(queueNow)
	}
	if got := due(state, true); got != 4*time.Hour {
		t.Fatalf("hot keyword due in %v", got)
	}
	state.NextDueAt = queueNow.Add(time.Hour)
	if got := due(state, true); got != time.Hour {
		t.Fatalf("an earlier due time moved to %v", got)
	}
	earlier := queueNow.Add(-30 * time.Hour)
	state.LastAttemptAt, state.UpdatedAt, state.NextDueAt = &earlier, queueNow, queueNow.Add(queueDefaults.CancelDelay)
	if got := due(state, true); got != queueDefaults.CancelDelay {
		t.Fatalf("a cancelled keyword is due in %v", got)
	}
}

// TestLargeManualRunIsSpread keeps hundreds of targets of one manual run from becoming due together, while
// small manual runs and queue batches keep the plain interval.
func TestLargeManualRunIsSpread(t *testing.T) {
	settle := func(count int, queued bool) []model.CrawlState {
		run := model.ScraperRun{ID: "r", Source: model.SourceTikTok, Status: model.RunCompleted, Queued: queued, StartedAt: &queueNow}
		states := map[string]model.CrawlState{}
		for index := range count {
			key := fmt.Sprint("seed", index)
			state := newCrawlState(defaults(model.SourceTikTok), model.SourceTikTok, model.TargetKindSeed, key, queueNow)
			states[state.ID] = state
			run.Input.Targets = append(run.Input.Targets, model.PollTarget{Kind: model.TargetKindSeed, TargetKey: key})
			run.TargetResults = append(run.TargetResults, model.TargetResult{Kind: model.TargetKindSeed, Key: key, State: model.TargetCompleted, PostsPerDay: 2, LatestPublishedAt: &queueNow})
		}
		return settleTargets(defaults(model.SourceYouTube), run, states, nil, queueNow)
	}
	perHour, total := map[int]int{}, time.Duration(0)
	for _, state := range settle(600, false) {
		wait := state.NextDueAt.Sub(queueNow)
		if wait < 12*time.Hour || wait >= 36*time.Hour || state.IntervalHours != 24 {
			t.Fatalf("wait = %v, interval = %d", wait, state.IntervalHours)
		}
		perHour[int(wait/time.Hour)]++
		total += wait
	}
	for hour, count := range perHour {
		if count > 60 {
			t.Fatalf("%d of 600 seeds due in hour %d", count, hour)
		}
	}
	if average := total / 600; len(perHour) != 24 || average < 23*time.Hour || average > 25*time.Hour {
		t.Fatalf("hours = %d, average wait = %v", len(perHour), average)
	}
	for _, state := range append(settle(queueDefaults.BatchSize, false), settle(600, true)...) {
		if state.NextDueAt.Sub(queueNow) != 24*time.Hour {
			t.Fatalf("wait = %v", state.NextDueAt.Sub(queueNow))
		}
	}
}

// TestStatusShowsKeywordPause reports the rest of keywords without calling the source paused.
func TestStatusShowsKeywordPause(t *testing.T) {
	queue, store := newQueue(t)
	store.addKeywords(model.SourceThreads, 1, 30*24*time.Hour)
	until := queueNow.Add(time.Hour)
	store.sources[model.SourceThreads] = model.SourceQueueState{Source: model.SourceThreads, KeywordsPausedUntil: &until}
	got := status(t, queue, store, model.SourceThreads)
	if got.State != model.QueueIdle || got.KeywordsPausedUntil == nil || !got.NextBatchAt.Equal(until) || got.SearchBudget != 0 || got.SearchResetAt != nil {
		t.Fatalf("status = %+v", got)
	}
	if err := queue.Resume(context.Background(), model.SourceThreads); err != nil {
		t.Fatal(err)
	}
	if got := status(t, queue, store, model.SourceThreads); got.KeywordsPausedUntil != nil || got.State != model.QueueWaiting {
		t.Fatalf("after resuming = %+v", got)
	}
}
