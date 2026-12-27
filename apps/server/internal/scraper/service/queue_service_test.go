package service

import (
	"context"
	"fmt"
	"io"
	"log/slog"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

var queueNow = time.Date(2026, 12, 24, 5, 0, 0, 0, time.UTC)

// queueStore keeps queue state, runs and targets in memory.
type queueStore struct {
	configs  []model.ScraperConfig
	seeds    map[model.Source][]model.SeedChannel
	keywords map[model.Source][]model.ScraperKeyword
	states   map[string]model.CrawlState
	sources  map[model.Source]model.SourceQueueState
	active   []model.ScraperRun
	finished []model.ScraperRun
	settled  []string
	batches  []model.ScraperRun
	settings map[model.Source]model.StoredQueueSettings
	err      error
}

// queueDefaults are the settings shared by every source; defaults adds what one source changes.
var queueDefaults = model.DefaultQueueSettings(model.SourceYouTube)

// facebookTargetsPerDay is the daily cap an admin may set for Facebook; there is none by default.
const facebookTargetsPerDay = 600

// cappedFacebook returns Facebook settings with that cap and a gap that stretches after blocks.
func cappedFacebook() model.QueueSettings {
	cfg := defaults(model.SourceFacebook)
	cfg.TargetsPerDay, cfg.PaceBlockFactor, cfg.PaceMax = facebookTargetsPerDay, 2, 4
	return cfg
}

// capFacebook saves the cap in the store the queue reads.
func (q *queueStore) capFacebook() {
	q.settings[model.SourceFacebook] = model.StoredQueueSettings{Source: model.SourceFacebook, Values: map[string]float64{"targets_per_day": facebookTargetsPerDay}}
}

// defaults returns the queue settings of a source that no admin changed.
func defaults(source model.Source) model.QueueSettings { return model.DefaultQueueSettings(source) }

func (q *queueStore) FindAll(context.Context) ([]model.ScraperConfig, error) { return q.configs, nil }
func (q *queueStore) ListActive(context.Context) ([]model.ScraperRun, error) { return q.active, nil }

func (q *queueStore) Unsettled(_ context.Context, source model.Source, _ time.Time) ([]model.ScraperRun, error) {
	var runs []model.ScraperRun
	for _, run := range q.finished {
		if run.Source == source && run.QueueSettledAt == nil {
			runs = append(runs, run)
		}
	}
	return runs, nil
}

func (q *queueStore) FinishedSince(_ context.Context, source model.Source, since time.Time) ([]model.ScraperRun, error) {
	var runs []model.ScraperRun
	for _, run := range q.finished {
		if run.Source == source && run.FinishedAt != nil && !run.FinishedAt.Before(since) {
			runs = append(runs, run)
		}
	}
	return runs, nil
}

func (q *queueStore) MarkSettled(_ context.Context, id string, at time.Time) error {
	for index := range q.finished {
		if q.finished[index].ID == id {
			q.finished[index].QueueSettledAt = &at
		}
	}
	q.settled = append(q.settled, id)
	return nil
}

func (q *queueStore) States(_ context.Context, source model.Source) (map[string]model.CrawlState, error) {
	states := map[string]model.CrawlState{}
	for id, state := range q.states {
		if state.Source == source {
			states[id] = state
		}
	}
	return states, nil
}

func (q *queueStore) SaveStates(_ context.Context, states []model.CrawlState) error {
	for _, state := range states {
		q.states[state.ID] = state
	}
	return nil
}

func (q *queueStore) Source(_ context.Context, source model.Source) (model.SourceQueueState, error) {
	if state, ok := q.sources[source]; ok {
		return state, nil
	}
	return model.SourceQueueState{Source: source}, nil
}

func (q *queueStore) SaveSource(_ context.Context, state model.SourceQueueState) error {
	q.sources[state.Source] = state
	return nil
}

func (q *queueStore) ResumeSource(_ context.Context, source model.Source) error {
	state := q.sources[source]
	state.Source, state.StoppedAt, state.StopReason, state.PausedUntil, state.FailedRuns, state.BlockedRuns = source, nil, "", nil, 0, 0
	state.KeywordsPausedUntil, state.BlockedSearchRuns = nil, 0
	q.sources[source] = state
	return nil
}

func (q *queueStore) Settings(_ context.Context, source model.Source) (model.StoredQueueSettings, error) {
	settings := q.settings[source]
	settings.Source = source
	return settings, nil
}

func (q *queueStore) SaveSettings(_ context.Context, settings model.StoredQueueSettings) (model.StoredQueueSettings, error) {
	if q.settings[settings.Source].Revision != settings.Revision {
		return settings, model.ErrConfigRevisionConflict
	}
	settings.Revision++
	q.settings[settings.Source] = settings
	return settings, nil
}

func (q *queueStore) CreateQueued(_ context.Context, source model.Source, targets []model.PollTarget, tune func(*model.RuntimeOverrides)) (model.ScraperRun, error) {
	if q.err != nil {
		return model.ScraperRun{}, q.err
	}
	options := model.RuntimeOverrides{}
	if tune != nil {
		tune(&options)
	}
	run := model.ScraperRun{ID: fmt.Sprintf("run-%d", len(q.batches)+1), Source: source, Status: model.RunRunning, Queued: true,
		StartedAt: &queueNow, Input: model.PollInput{Targets: targets, Options: &options}}
	q.batches = append(q.batches, run)
	q.active = append(q.active, run)
	return run, nil
}

type queueSeeds struct{ store *queueStore }

func (r queueSeeds) FindActive(_ context.Context, source model.Source) ([]model.SeedChannel, error) {
	return r.store.seeds[source], nil
}

type queueKeywords struct{ store *queueStore }

func (r queueKeywords) FindActive(_ context.Context, source model.Source) ([]model.ScraperKeyword, error) {
	return r.store.keywords[source], nil
}

// newQueue builds a queue over every browser source with enabled schedules.
func newQueue(t *testing.T) (*QueueService, *queueStore) {
	t.Helper()
	store := &queueStore{seeds: map[model.Source][]model.SeedChannel{}, keywords: map[model.Source][]model.ScraperKeyword{},
		states: map[string]model.CrawlState{}, sources: map[model.Source]model.SourceQueueState{},
		settings: map[model.Source]model.StoredQueueSettings{}}
	sources := []model.Source{model.SourceFacebook, model.SourceThreads, model.SourceTikTok, model.SourceYouTube}
	for _, source := range sources {
		store.configs = append(store.configs, scheduled(source, true, true))
	}
	queue, err := NewQueueService(QueueDependencies{Configs: store, Seeds: queueSeeds{store}, Keywords: queueKeywords{store}, Runs: store,
		States: store, Creator: store, Logger: slog.New(slog.NewTextHandler(io.Discard, nil))}, sources, time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	queue.now = func() time.Time { return queueNow }
	return queue, store
}

// addDue registers count seeds that became due the given time ago.
func (q *queueStore) addDue(source model.Source, count int, overdue time.Duration) {
	for index := range count {
		key := fmt.Sprintf("%s-%03d", source, index)
		q.seeds[source] = append(q.seeds[source], model.SeedChannel{TargetKey: key, DisplayName: key, CreatedAt: queueNow.Add(-90 * 24 * time.Hour)})
		state := newCrawlState(defaults(source), source, model.TargetKindSeed, key, queueNow)
		state.NextDueAt = queueNow.Add(-overdue)
		q.states[state.ID] = state
	}
}

func tick(t *testing.T, queue *QueueService) {
	t.Helper()
	if err := queue.Tick(context.Background()); err != nil {
		t.Fatal(err)
	}
}

// TestParseQueueSources rejects News, unknown and repeated names.
func TestParseQueueSources(t *testing.T) {
	if sources, err := ParseQueueSources(" tiktok, facebook ,"); err != nil || len(sources) != 2 || sources[0] != model.SourceTikTok {
		t.Fatalf("sources = %v, %v", sources, err)
	}
	if sources, err := ParseQueueSources(""); err != nil || sources != nil {
		t.Fatalf("empty = %v, %v", sources, err)
	}
	for _, raw := range []string{"news", "myspace", "tiktok,tiktok"} {
		if _, err := ParseQueueSources(raw); err == nil {
			t.Fatalf("accepted %q", raw)
		}
	}
}

// TestNewTargetsAreSpreadAndKeywordsAreImmediate seeds a day of due times but searches keywords at once.
func TestNewTargetsAreSpreadAndKeywordsAreImmediate(t *testing.T) {
	quarters := map[int]int{}
	for index := range 400 {
		state := newCrawlState(defaults(model.SourceThreads), model.SourceThreads, model.TargetKindSeed, fmt.Sprint("seed", index), queueNow)
		wait := state.NextDueAt.Sub(queueNow)
		if wait < 0 || wait >= 24*time.Hour {
			t.Fatalf("wait = %v", wait)
		}
		quarters[int(wait/(6*time.Hour))]++
	}
	for quarter := range 4 {
		if quarters[quarter] < 60 {
			t.Fatalf("uneven spread: %v", quarters)
		}
	}
	if state := newCrawlState(defaults(model.SourceThreads), model.SourceThreads, model.TargetKindKeyword, "q", queueNow); !state.NextDueAt.Equal(queueNow) {
		t.Fatalf("keyword due %v", state.NextDueAt)
	}
}

// TestLanesRunOneBrowserEach starts one run per lane, alternates Facebook and Threads, and caps batches.
func TestLanesRunOneBrowserEach(t *testing.T) {
	queue, store := newQueue(t)
	for _, source := range []model.Source{model.SourceFacebook, model.SourceThreads, model.SourceTikTok, model.SourceYouTube} {
		store.addDue(source, 60, time.Hour)
	}
	tick(t, queue)
	if len(store.batches) != 3 {
		t.Fatalf("batches = %d", len(store.batches))
	}
	first := map[model.Source]model.ScraperRun{}
	for _, run := range store.batches {
		first[run.Source] = run
		if len(run.Input.Targets) != queueDefaults.BatchSize {
			t.Fatalf("%s batch size %d", run.Source, len(run.Input.Targets))
		}
	}
	if _, ok := first[model.SourceFacebook]; !ok {
		t.Fatalf("lane 2 started %v", first)
	}
	if options := first[model.SourceTikTok].Input.Options; options.TargetDelayMinSeconds == nil || *options.TargetDelayMaxSeconds <= *options.TargetDelayMinSeconds {
		t.Fatalf("tiktok pace missing: %+v", options)
	}
	tick(t, queue)
	if len(store.batches) != 3 {
		t.Fatal("started a second run in a busy lane")
	}
	// Facebook still has due seeds, but Threads waited longer.
	store.active = nil
	queue.now = func() time.Time { return queueNow.Add(time.Minute) }
	tick(t, queue)
	threads := 0
	for _, run := range store.batches[3:] {
		if run.Source == model.SourceFacebook {
			t.Fatal("Facebook ran twice in a row")
		}
		if run.Source == model.SourceThreads {
			threads++
		}
	}
	if threads != 1 {
		t.Fatalf("threads batches = %d", threads)
	}
}

// TestDisabledOrPausedSourcesDoNotRun honours the schedule switch and the pause after failures.
func TestDisabledOrPausedSourcesDoNotRun(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceFacebook, 30, time.Hour)
	store.addDue(model.SourceTikTok, 30, time.Hour)
	store.configs[0].Schedule.IsEnabled = false
	until := queueNow.Add(time.Minute)
	store.sources[model.SourceTikTok] = model.SourceQueueState{Source: model.SourceTikTok, PausedUntil: &until}
	tick(t, queue)
	if len(store.batches) != 0 {
		t.Fatalf("started %v", store.batches)
	}
	queue.now = func() time.Time { return until }
	tick(t, queue)
	if len(store.batches) != 1 || store.batches[0].Source != model.SourceTikTok {
		t.Fatalf("after pause: %v", store.batches)
	}
}

// TestSelectBatch covers waiting for a fuller batch, the keyword share of a batch and paused searches.
func TestSelectBatch(t *testing.T) {
	_, store := newQueue(t)
	store.addDue(model.SourceThreads, 3, time.Minute)
	targets := map[string]model.PollTarget{}
	for id, state := range store.states {
		targets[id] = model.PollTarget{Kind: state.Kind, TargetKey: state.Key}
	}
	if batch := selectBatch(queueDefaults, targets, store.states, nil, searchLimits{}, queueNow); batch != nil {
		t.Fatalf("started a small fresh batch: %v", batch)
	}
	if batch := selectBatch(queueDefaults, targets, store.states, nil, searchLimits{}, queueNow.Add(queueDefaults.BatchWait)); len(batch) != 3 {
		t.Fatalf("overdue batch = %v", batch)
	}
	for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok} {
		targets, states := map[string]model.PollTarget{}, map[string]model.CrawlState{}
		for index := range 40 {
			seed := newCrawlState(defaults(source), source, model.TargetKindSeed, fmt.Sprint("s", index), queueNow)
			seed.NextDueAt = queueNow.Add(-10 * time.Hour)
			keyword := newCrawlState(defaults(source), source, model.TargetKindKeyword, fmt.Sprint("k", index), queueNow)
			states[seed.ID], states[keyword.ID] = seed, keyword
			targets[seed.ID] = model.PollTarget{Kind: seed.Kind, TargetKey: seed.Key}
			targets[keyword.ID] = model.PollTarget{Kind: keyword.Kind, Query: keyword.Key}
		}
		count := func(limits searchLimits) int {
			keywords := 0
			batch := selectBatch(queueDefaults, targets, states, nil, limits, queueNow)
			if len(batch) != queueDefaults.BatchSize {
				t.Fatalf("%s batch = %d", source, len(batch))
			}
			for _, target := range batch {
				if target.Kind == model.TargetKindKeyword {
					keywords++
				}
			}
			return keywords
		}
		if got := count(searchLimits{}); got != queueDefaults.KeywordsPerBatch {
			t.Fatalf("%s keywords = %d", source, got)
		}
		until := queueNow.Add(time.Hour)
		if got := count(searchLimits{pausedUntil: &until}); got != 0 {
			t.Fatalf("%s keywords while searches rest = %d", source, got)
		}
	}
}

// TestSettleTargets maps every reported outcome to the next due time.
func TestSettleTargets(t *testing.T) {
	limit := 50
	posted := queueNow.Add(-time.Hour)
	code, blocked := "HTTP_404", "SEARCH_BLOCKED"
	ago := func(days int) *time.Time {
		at := queueNow.Add(-time.Duration(days) * 24 * time.Hour)
		return &at
	}
	cases := []struct {
		name    string
		result  *model.TargetResult
		prepare func(*model.CrawlState)
		kind    string
		status  model.RunStatus
		want    time.Duration // from now; negative means unchanged
	}{
		{name: "busy", result: &model.TargetResult{State: "COMPLETED", ItemCount: 45, PostsPerDay: 45, LatestPublishedAt: &posted}, want: 6 * time.Hour},
		{name: "active", result: &model.TargetResult{State: "COMPLETED", ItemCount: 25, PostsPerDay: 25}, want: 12 * time.Hour},
		{name: "ordinary", result: &model.TargetResult{State: "COMPLETED", ItemCount: 9, PostsPerDay: 2, LatestPublishedAt: ago(1)}, want: 24 * time.Hour},
		{name: "just under three quiet days", result: &model.TargetResult{State: "COMPLETED", ItemCount: 1, LatestPublishedAt: ago(2)}, want: 24 * time.Hour},
		{name: "three quiet days", result: &model.TargetResult{State: "COMPLETED", ItemCount: 1, LatestPublishedAt: ago(3)}, want: 48 * time.Hour},
		{name: "quiet week", result: &model.TargetResult{State: "COMPLETED"}, prepare: func(s *model.CrawlState) { s.LatestPublishedAt = ago(7) }, want: 72 * time.Hour},
		{name: "posts again after a quiet week", result: &model.TargetResult{State: "COMPLETED", ItemCount: 1, PostsPerDay: 1, LatestPublishedAt: &posted},
			prepare: func(s *model.CrawlState) { s.LatestPublishedAt = ago(7) }, want: 24 * time.Hour},
		{name: "first crawl found nothing", result: &model.TargetResult{State: "COMPLETED"}, want: 48 * time.Hour},
		{name: "still nothing", result: &model.TargetResult{State: "COMPLETED"}, prepare: func(s *model.CrawlState) { s.CreatedAt = *ago(3) }, want: 72 * time.Hour},
		{name: "dormant", result: &model.TargetResult{State: "COMPLETED"}, prepare: func(s *model.CrawlState) { s.CreatedAt = queueNow.Add(-15 * 24 * time.Hour) }, want: 72 * time.Hour},
		{name: "partial counts as success", result: &model.TargetResult{State: "FAILED", ItemCount: 30, PostsPerDay: 30, ErrorCode: &code}, want: 12 * time.Hour},
		{name: "failed", result: &model.TargetResult{State: "FAILED", ErrorCode: &code}, want: 15 * time.Minute},
		{name: "failed twice", result: &model.TargetResult{State: "FAILED", ErrorCode: &code}, prepare: func(s *model.CrawlState) { s.ConsecutiveFailures = 1 }, want: 15 * time.Minute},
		{name: "failed three times", result: &model.TargetResult{State: "FAILED", ErrorCode: &code}, prepare: func(s *model.CrawlState) { s.ConsecutiveFailures = 2 }, want: 24 * time.Hour},
		{name: "busy seed failed repeatedly", result: &model.TargetResult{State: "FAILED", ErrorCode: &code},
			prepare: func(s *model.CrawlState) { rate := 50.0; s.PostsPerDay, s.ConsecutiveFailures = &rate, 20 }, want: 6 * time.Hour},
		{name: "not attempted", result: &model.TargetResult{State: "NOT_ATTEMPTED"}, status: model.RunFailed, want: -1},
		{name: "scraper died", status: model.RunUnknown, want: 15 * time.Minute},
		{name: "scraper died repeatedly", status: model.RunUnknown, prepare: func(s *model.CrawlState) { s.ConsecutiveFailures = 2 }, want: 24 * time.Hour},
		{name: "cancelled", status: model.RunCancelled, want: 15 * time.Minute},
		{name: "keyword", kind: model.TargetKindKeyword, result: &model.TargetResult{State: "COMPLETED", ItemCount: 3}, want: 6 * time.Hour},
		{name: "keyword failed", kind: model.TargetKindKeyword, result: &model.TargetResult{State: "FAILED", ErrorCode: &code}, want: 15 * time.Minute},
		{name: "keyword failed repeatedly", kind: model.TargetKindKeyword, result: &model.TargetResult{State: "FAILED", ErrorCode: &code},
			prepare: func(s *model.CrawlState) { s.ConsecutiveFailures = 2 }, want: 6 * time.Hour},
		{name: "keyword blocked", kind: model.TargetKindKeyword, result: &model.TargetResult{State: "FAILED", ErrorCode: &blocked}, want: 5 * time.Minute},
	}
	for _, test := range cases {
		t.Run(test.name, func(t *testing.T) {
			kind := test.kind
			if kind == "" {
				kind = model.TargetKindSeed
			}
			state := newCrawlState(defaults(model.SourceThreads), model.SourceThreads, kind, "a", queueNow)
			state.NextDueAt = queueNow.Add(-time.Hour)
			if test.prepare != nil {
				test.prepare(&state)
			}
			status := test.status
			if status == "" {
				status = model.RunCompleted
			}
			run := model.ScraperRun{ID: "r", Source: model.SourceThreads, Status: status, Queued: true, StartedAt: &queueNow,
				Input: model.PollInput{Targets: []model.PollTarget{{Kind: kind, TargetKey: "a", Query: "a"}}, Options: &model.RuntimeOverrides{SeedItemLimit: &limit}}}
			if test.result != nil {
				test.result.Kind, test.result.Key = kind, "a"
				run.TargetResults = []model.TargetResult{*test.result}
			}
			states := map[string]model.CrawlState{state.ID: state}
			changed := settleTargets(defaults(model.SourceTikTok), run, states, nil, queueNow)
			if test.want < 0 {
				if len(changed) != 0 {
					t.Fatalf("changed %v", changed)
				}
				return
			}
			if len(changed) != 1 || changed[0].NextDueAt.Sub(queueNow) != test.want {
				t.Fatalf("changed = %+v", changed)
			}
			if again := settleTargets(defaults(model.SourceTikTok), run, states, nil, queueNow.Add(time.Hour)); len(again) != 0 {
				t.Fatal("the same run was applied twice")
			}
		})
	}
}

// TestSettleSource rests failing sources for the same time after every run and adapts the TikTok pace.
func TestSettleSource(t *testing.T) {
	code := "RATE_LIMITED"
	failed := model.ScraperRun{ID: "1", Source: model.SourceTikTok, Status: model.RunFailed, StartedAt: &queueNow, TargetResults: []model.TargetResult{{State: "FAILED", ErrorCode: &code}}}
	state := settleSource(defaults(model.SourceTikTok), model.SourceQueueState{Source: model.SourceTikTok}, failed, time.Time{}, queueNow)
	if state.PausedUntil == nil || state.PausedUntil.Sub(queueNow) != 5*time.Minute || state.TargetDelaySeconds <= queueDefaults.DelayStart.Seconds() {
		t.Fatalf("blocked = %+v", state)
	}
	if again := settleSource(defaults(model.SourceTikTok), state, failed, time.Time{}, queueNow); again.FailedRuns != 1 {
		t.Fatal("the same run was applied twice")
	}
	failed.ID = "2"
	slower := settleSource(defaults(model.SourceTikTok), state, failed, time.Time{}, queueNow)
	if slower.PausedUntil.Sub(queueNow) != 5*time.Minute {
		t.Fatalf("second pause = %v", slower.PausedUntil.Sub(queueNow))
	}
	calm := settleSource(defaults(model.SourceTikTok), slower, model.ScraperRun{ID: "3", Source: model.SourceTikTok, Status: model.RunCompleted, StartedAt: &queueNow}, time.Time{}, queueNow)
	if calm.PausedUntil != nil || calm.FailedRuns != 0 || calm.TargetDelaySeconds >= slower.TargetDelaySeconds {
		t.Fatalf("calm = %+v", calm)
	}
	died := settleSource(defaults(model.SourceFacebook), model.SourceQueueState{Source: model.SourceFacebook}, model.ScraperRun{ID: "4", Source: model.SourceFacebook, Status: model.RunUnknown}, time.Time{}, queueNow)
	if died.PausedUntil.Sub(queueNow) != queueDefaults.ErrorPause {
		t.Fatalf("died = %+v", died)
	}
}

// TestSettleSourceStops keeps a source off when its account needs its owner or blocks keep coming.
func TestSettleSourceStops(t *testing.T) {
	failed := func(source model.Source, id, code string) model.ScraperRun {
		return model.ScraperRun{ID: id, Source: source, Status: model.RunFailed, StartedAt: &queueNow, Error: &model.RunError{Code: code}}
	}
	for _, code := range []string{"AUTH_REQUIRED", "SESSION_EXPIRED", "CHALLENGE_REQUIRED"} {
		state := settleSource(defaults(model.SourceFacebook), model.SourceQueueState{Source: model.SourceFacebook}, failed(model.SourceFacebook, "1", code), time.Time{}, queueNow)
		if state.StoppedAt == nil || state.StopReason != code {
			t.Fatalf("%s did not stop Facebook: %+v", code, state)
		}
	}
	endless := model.SourceQueueState{Source: model.SourceTikTok}
	for index := range 10 {
		endless = settleSource(defaults(model.SourceTikTok), endless, failed(model.SourceTikTok, fmt.Sprint(index), "CHALLENGE_REQUIRED"), time.Time{}, queueNow)
	}
	if endless.StoppedAt != nil || endless.PausedUntil.Sub(queueNow) != 5*time.Minute {
		t.Fatalf("ten blocked runs = %+v", endless)
	}
	stopping := defaults(model.SourceTikTok)
	stopping.MaxBlockedRuns = 3
	state := model.SourceQueueState{Source: model.SourceTikTok}
	for index, code := range []string{"CHALLENGE_REQUIRED", "RATE_LIMITED", "ACCESS_DENIED_HTTP_403"} {
		if state.StoppedAt != nil {
			t.Fatalf("stopped after %d blocked runs", index)
		}
		state = settleSource(stopping, state, failed(model.SourceTikTok, fmt.Sprint(index), code), time.Time{}, queueNow)
	}
	if state.StoppedAt == nil || state.StopReason != "BLOCKED_REPEATEDLY" {
		t.Fatalf("three blocked runs = %+v", state)
	}
	mixed := settleSource(stopping, model.SourceQueueState{Source: model.SourceTikTok, BlockedRuns: 2}, failed(model.SourceTikTok, "9", "BROWSER_FAILED"), time.Time{}, queueNow)
	if mixed.StoppedAt != nil || mixed.BlockedRuns != 0 {
		t.Fatalf("ordinary failure = %+v", mixed)
	}
}

// TestStoppedSourceWaitsForAdmin resumes a stopped source only after its configuration is saved again.
func TestStoppedSourceWaitsForAdmin(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceTikTok, 1, time.Hour)
	stopped := queueNow.Add(-24 * time.Hour)
	store.sources[model.SourceTikTok] = model.SourceQueueState{Source: model.SourceTikTok, StoppedAt: &stopped, StopReason: "BLOCKED_REPEATEDLY", BlockedRuns: 3}
	for index := range store.configs {
		store.configs[index].UpdatedAt = stopped.Add(-time.Hour)
	}
	tick(t, queue)
	if len(store.batches) != 0 {
		t.Fatal("a stopped source started a batch")
	}
	for index := range store.configs {
		store.configs[index].UpdatedAt = stopped.Add(time.Hour)
	}
	tick(t, queue)
	if state := store.sources[model.SourceTikTok]; len(store.batches) != 1 || state.StoppedAt != nil || state.BlockedRuns != 0 {
		t.Fatalf("batches=%d state=%+v", len(store.batches), state)
	}
}

// TestTickSettlesBeforeStarting applies finished outcomes once and does not pick those targets again.
func TestTickSettlesBeforeStarting(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceYouTube, 1, time.Hour)
	tick(t, queue)
	run := store.batches[0]
	run.Status = model.RunCompleted
	run.TargetResults = []model.TargetResult{{Kind: model.TargetKindSeed, Key: run.Input.Targets[0].TargetKey, State: model.TargetCompleted, PostsPerDay: 1}}
	store.active, store.finished = nil, []model.ScraperRun{run}
	tick(t, queue)
	tick(t, queue)
	if len(store.batches) != 1 || len(store.settled) != 1 {
		t.Fatalf("batches=%d settled=%v", len(store.batches), store.settled)
	}
}

// TestScheduleServiceLeavesQueuedSources keeps slots from starting runs the queue owns.
func TestScheduleServiceLeavesQueuedSources(t *testing.T) {
	runs := &scheduleRuns{runs: map[string]model.ScraperRun{}}
	creator := &scheduleCreator{runs: runs}
	configs := scheduleConfigs{items: []model.ScraperConfig{scheduled(model.SourceTikTok, true, true), scheduled(model.SourceNews, true, true)}}
	schedules, err := NewScheduleService(configs, runs, creator, slog.New(slog.NewTextHandler(io.Discard, nil)), time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	queue, _ := newQueue(t)
	schedules.WithQueue(queue).now = func() time.Time { return queueNow }
	if err := schedules.DispatchDue(context.Background()); err != nil {
		t.Fatal(err)
	}
	if len(creator.calls) != 1 || creator.calls[0][:4] != "news" {
		t.Fatalf("calls = %v", creator.calls)
	}
}

// TestCreateQueuedFreezesTheBatch sends exactly the chosen targets with the tuned options.
func TestCreateQueuedFreezesTheBatch(t *testing.T) {
	s, repo, client, _, _, _ := runHarness(t)
	delay := 40.0
	run, err := s.CreateQueued(context.Background(), model.SourceThreads, []model.PollTarget{{Kind: model.TargetKindSeed, TargetKey: "one"}},
		func(options *model.RuntimeOverrides) { options.TargetDelaySeconds = &delay })
	if err != nil || !run.Queued || run.Trigger != model.TriggerScheduled || run.ScheduledFor != nil || run.Counts.TargetsRequested != 1 {
		t.Fatalf("run = %+v, %v", run, err)
	}
	if len(client.inputs) != 1 || len(client.inputs[0].Targets) != 1 || *client.inputs[0].Options.TargetDelaySeconds != delay || repo.run.ID != run.ID {
		t.Fatalf("inputs = %+v", client.inputs)
	}
	if _, err := s.CreateQueued(context.Background(), model.SourceThreads, nil, nil); err == nil {
		t.Fatal("accepted an empty batch")
	}
}

// slotScheduler builds a slot scheduler over the queue's configurations, sharing its lanes.
func slotScheduler(t *testing.T, queue *QueueService, store *queueStore) (*ScheduleService, *scheduleCreator) {
	t.Helper()
	runs := &scheduleRuns{runs: map[string]model.ScraperRun{}}
	creator := &scheduleCreator{runs: runs}
	schedules, err := NewScheduleService(store, activeRuns{runs, store}, creator, slog.New(slog.DiscardHandler), time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	schedules.WithQueue(queue).now = func() time.Time { return queueNow }
	return schedules, creator
}

// activeRuns looks slots up in the schedule fixture and active runs in the queue fixture.
type activeRuns struct {
	*scheduleRuns
	store *queueStore
}

func (r activeRuns) ListActive(ctx context.Context) ([]model.ScraperRun, error) {
	return r.store.ListActive(ctx)
}

// dispatch checks the due slots once.
func dispatch(t *testing.T, schedules *ScheduleService) {
	t.Helper()
	if err := schedules.DispatchDue(context.Background()); err != nil {
		t.Fatal(err)
	}
}

// TestModeDecidesWhoCrawls lets a stored mode override the server default in both directions.
func TestModeDecidesWhoCrawls(t *testing.T) {
	tests := map[string]struct {
		mode      model.ScheduleMode
		byDefault bool
		queued    bool
	}{
		"default queue":     {byDefault: true, queued: true},
		"default schedule":  {},
		"switched to slots": {mode: model.ScheduleModeSlots, byDefault: true},
		"switched to queue": {mode: model.ScheduleModeQueue, queued: true},
	}
	for name, test := range tests {
		t.Run(name, func(t *testing.T) {
			queue, store := newQueue(t)
			if !test.byDefault {
				queue.sources = nil
			}
			cfg := scheduled(model.SourceYouTube, true, true)
			cfg.Schedule.Mode = test.mode
			store.configs = []model.ScraperConfig{cfg}
			store.addDue(model.SourceYouTube, 1, time.Hour)
			schedules, creator := slotScheduler(t, queue, store)
			tick(t, queue)
			dispatch(t, schedules)
			batches, slots := 0, 1
			if test.queued {
				batches, slots = 1, 0
			}
			if len(store.batches) != batches || len(creator.calls) != slots {
				t.Fatalf("batches = %d, slots = %v", len(store.batches), creator.calls)
			}
			if got := status(t, queue, store, model.SourceYouTube); (got != nil) != test.queued {
				t.Fatalf("status = %+v", got)
			}
		})
	}
	queue, _ := newQueue(t)
	if queue.Queued(model.ScraperConfig{Source: model.SourceNews, Schedule: model.Schedule{Mode: model.ScheduleModeQueue}}) {
		t.Fatal("the queue took News")
	}
}

// TestSlotModeStillSettles keeps the crawl states of a source in slot mode current.
func TestSlotModeStillSettles(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceTikTok, 1, time.Hour)
	for index := range store.configs {
		store.configs[index].Schedule.Mode = model.ScheduleModeSlots
	}
	key := store.seeds[model.SourceTikTok][0].TargetKey
	store.finished = []model.ScraperRun{{ID: "slot", Source: model.SourceTikTok, Status: model.RunCompleted, StartedAt: &queueNow,
		Input:         model.PollInput{Targets: []model.PollTarget{{Kind: model.TargetKindSeed, TargetKey: key}}},
		TargetResults: []model.TargetResult{{Kind: model.TargetKindSeed, Key: key, State: model.TargetCompleted, PostsPerDay: 50}}}}
	tick(t, queue)
	state := store.states[model.CrawlStateID(model.SourceTikTok, model.TargetKindSeed, key)]
	if state.LastSuccessAt == nil || state.IntervalHours != 6 || len(store.batches) != 0 {
		t.Fatalf("state = %+v, batches = %d", state, len(store.batches))
	}
}

// TestSlotsShareLanes makes a slot wait for the browser of its lane, and the queue wait for that slot.
func TestSlotsShareLanes(t *testing.T) {
	queue, store := newQueue(t)
	store.configs[0].Schedule.Mode = model.ScheduleModeSlots // Facebook
	store.configs[2].Schedule.Mode = model.ScheduleModeSlots // TikTok, in a lane of its own
	store.addDue(model.SourceThreads, 1, time.Hour)
	schedules, creator := slotScheduler(t, queue, store)
	tick(t, queue)
	if len(store.batches) != 1 || store.batches[0].Source != model.SourceThreads {
		t.Fatalf("batches = %+v", store.batches)
	}
	dispatch(t, schedules)
	if len(creator.calls) != 1 || creator.calls[0][:6] != "tiktok" {
		t.Fatalf("calls while Threads runs = %v", creator.calls)
	}
	store.active = nil
	tick(t, queue)
	if len(store.batches) != 1 {
		t.Fatal("the queue took the lane before the waiting slot")
	}
	dispatch(t, schedules)
	if len(creator.calls) != 2 || creator.calls[1][:8] != "facebook" {
		t.Fatalf("calls after Threads finished = %v", creator.calls)
	}
	tick(t, queue)
	if len(store.batches) != 2 {
		t.Fatal("the queue still waits after the slot started")
	}
}
