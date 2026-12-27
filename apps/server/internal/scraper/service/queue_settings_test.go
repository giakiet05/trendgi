package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// save stores queue settings on top of the current revision and fails the test when they are refused.
func save(t *testing.T, queue *QueueService, source model.Source, values map[string]float64) model.QueueSettingsView {
	t.Helper()
	current, err := queue.GetSettings(context.Background(), source)
	if err != nil {
		t.Fatal(err)
	}
	view, err := queue.SaveSettings(context.Background(), source, current.Revision, values)
	if err != nil {
		t.Fatal(err)
	}
	return view
}

// TestSavedSettingsDriveTheQueue starts batches with the saved size and spaces them by the saved cap, without
// a restart and only for the changed source.
func TestSavedSettingsDriveTheQueue(t *testing.T) {
	queue, store := newQueue(t)
	store.addDue(model.SourceFacebook, 60, time.Hour)
	store.addDue(model.SourceYouTube, 60, time.Hour)
	save(t, queue, model.SourceFacebook, map[string]float64{"batch_size": 30, "targets_per_day": 720})
	tick(t, queue)
	for _, run := range store.batches {
		if want := map[model.Source]int{model.SourceFacebook: 30, model.SourceYouTube: 25}[run.Source]; len(run.Input.Targets) != want {
			t.Fatalf("%s batch = %d, want %d", run.Source, len(run.Input.Targets), want)
		}
	}
	if next := store.sources[model.SourceFacebook].NextBatchAt; next == nil || !next.Equal(queueNow.Add(time.Hour)) {
		t.Fatalf("next batch = %v, want one hour later", next)
	}
	// A new cap does not wait out the gap of the old one.
	save(t, queue, model.SourceFacebook, map[string]float64{"targets_per_day": 900})
	if next := store.sources[model.SourceFacebook].NextBatchAt; next != nil {
		t.Fatalf("next batch still at %v", next)
	}
}

// TestSettingsKeepOnlyDifferences drops values equal to the default, returns left out settings to it and
// refuses a stale revision.
func TestSettingsKeepOnlyDifferences(t *testing.T) {
	queue, store := newQueue(t)
	view := save(t, queue, model.SourceThreads, map[string]float64{"batch_size": 25, "keyword_interval_hours": 4})
	if saved := store.settings[model.SourceThreads].Values; len(saved) != 1 || saved["keyword_interval_hours"] != 4 {
		t.Fatalf("saved = %v", saved)
	}
	if view.Revision != 1 || view.Current.KeywordInterval != 4*time.Hour || view.Defaults.KeywordInterval != 6*time.Hour {
		t.Fatalf("view = %+v", view)
	}
	if _, err := queue.SaveSettings(context.Background(), model.SourceThreads, 0, nil); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("stale save = %v", err)
	}
	if view = save(t, queue, model.SourceThreads, nil); view.Current != view.Defaults {
		t.Fatalf("reset = %+v", view.Current)
	}
}

// TestSettingsAreChecked refuses values out of range, contradicting ones and settings of other sources.
func TestSettingsAreChecked(t *testing.T) {
	for name, test := range map[string]struct {
		source model.Source
		values map[string]float64
		field  string
	}{
		"below the minimum":   {model.SourceFacebook, map[string]float64{"batch_size": 0}, "values.batch_size"},
		"above the maximum":   {model.SourceFacebook, map[string]float64{"batch_size": 101}, "values.batch_size"},
		"not whole":           {model.SourceFacebook, map[string]float64{"targets_per_day": 1.5}, "values.targets_per_day"},
		"unknown":             {model.SourceFacebook, map[string]float64{"nope": 1}, "values.nope"},
		"of another source":   {model.SourceThreads, map[string]float64{"searches_per_day": 10}, "values.searches_per_day"},
		"steps out of order":  {model.SourceThreads, map[string]float64{"busy_interval_hours": 20}, "values.busy_interval_hours"},
		"keywords over batch": {model.SourceThreads, map[string]float64{"batch_size": 4}, "values.keywords_per_batch"},
		"delay out of range":  {model.SourceTikTok, map[string]float64{"delay_start_seconds": 40}, "values.delay_start_seconds"},
		"news":                {model.SourceNews, nil, "source"},
	} {
		t.Run(name, func(t *testing.T) {
			queue, store := newQueue(t)
			_, err := queue.SaveSettings(context.Background(), test.source, 0, test.values)
			var invalid *model.ValidationError
			if !errors.As(err, &invalid) || invalid.Field != test.field {
				t.Fatalf("error = %v, want field %s", err, test.field)
			}
			if len(store.settings) != 0 {
				t.Fatalf("stored = %v", store.settings)
			}
		})
	}
}

// TestShorterIntervalsBringTargetsForward applies a shorter keyword interval to searches already scheduled and
// leaves longer ones, failed targets and other kinds alone.
func TestShorterIntervalsBringTargetsForward(t *testing.T) {
	queue, store := newQueue(t)
	crawled := queueNow.Add(-5 * time.Hour)
	add := func(kind, key string, failures int) string {
		state := newCrawlState(defaults(model.SourceTikTok), model.SourceTikTok, kind, key, crawled)
		rate := 1.0
		state.PostsPerDay, state.LatestPublishedAt, state.LastSuccessAt, state.LastAttemptAt = &rate, &crawled, &crawled, &crawled
		state.UpdatedAt, state.ConsecutiveFailures, state.NextDueAt = crawled, failures, queueNow.Add(19*time.Hour)
		store.states[state.ID] = state
		return state.ID
	}
	keyword, failed, seed := add(model.TargetKindKeyword, "q", 0), add(model.TargetKindKeyword, "bad", 1), add(model.TargetKindSeed, "s", 0)
	due := func(id string) time.Duration { return store.states[id].NextDueAt.Sub(queueNow) }
	save(t, queue, model.SourceTikTok, map[string]float64{"keyword_interval_hours": 8})
	if due(keyword) != 19*time.Hour {
		t.Fatalf("a longer interval moved the keyword to %v", due(keyword))
	}
	save(t, queue, model.SourceTikTok, map[string]float64{"keyword_interval_hours": 7})
	if due(keyword) != 2*time.Hour || due(failed) != 19*time.Hour || due(seed) != 19*time.Hour {
		t.Fatalf("due keyword %v, failed %v, seed %v", due(keyword), due(failed), due(seed))
	}
}

// TestDeploymentPaceIsTheTikTokDefault shows the pace of the deployment as default, and lets admins change it.
func TestDeploymentPaceIsTheTikTokDefault(t *testing.T) {
	queue, _ := newQueue(t)
	queue.WithTikTokPace(TikTokPace{BatchSize: 3, TargetDelay: 40 * time.Second})
	view := save(t, queue, model.SourceTikTok, map[string]float64{"delay_max_seconds": 60, "batch_size": 10})
	if view.Defaults.DelayStart != 40*time.Second || view.Defaults.BatchSize != 3 || view.Defaults.KeywordsPerBatch != 3 {
		t.Fatalf("defaults = %+v", view.Defaults)
	}
	if view.Current.DelayMax != time.Minute || view.Current.BatchSize != 10 {
		t.Fatalf("current = %+v", view.Current)
	}
}

// TestRetiredSettingsAreSkipped keeps the other saved values when a release drops one of the settings.
func TestRetiredSettingsAreSkipped(t *testing.T) {
	queue, store := newQueue(t)
	store.settings[model.SourceTikTok] = model.StoredQueueSettings{Source: model.SourceTikTok, Values: map[string]float64{"max_pause_minutes": 5, "blocked_pause_minutes": 7}, Revision: 2}
	view, err := queue.GetSettings(context.Background(), model.SourceTikTok)
	if err != nil || view.Current.BlockedPause != 7*time.Minute || view.Revision != 2 {
		t.Fatalf("view = %+v, %v", view, err)
	}
	save(t, queue, model.SourceTikTok, map[string]float64{"blocked_pause_minutes": 8})
	if saved := store.settings[model.SourceTikTok].Values; len(saved) != 1 || saved["blocked_pause_minutes"] != 8 {
		t.Fatalf("saved = %v", saved)
	}
}

// TestNoErrorWaitExceedsFifteenMinutes holds the limit every default wait after an error was given.
func TestNoErrorWaitExceedsFifteenMinutes(t *testing.T) {
	for _, source := range []model.Source{model.SourceFacebook, model.SourceThreads, model.SourceTikTok, model.SourceYouTube} {
		cfg := defaults(source)
		for name, wait := range map[string]time.Duration{"error": cfg.ErrorPause, "blocked": cfg.BlockedPause, "failed": cfg.FailedRetry, "lost": cfg.LostRetry, "cancelled": cfg.CancelDelay} {
			if wait <= 0 || wait > 15*time.Minute {
				t.Errorf("%s waits %v after %s", source, wait, name)
			}
		}
	}
}

// TestBrokenSavedSettingsFallBack keeps crawling with the defaults when stored values no longer pass the checks.
func TestBrokenSavedSettingsFallBack(t *testing.T) {
	queue, store := newQueue(t)
	store.settings[model.SourceThreads] = model.StoredQueueSettings{Source: model.SourceThreads, Values: map[string]float64{"batch_size": 5000}, Revision: 4}
	store.addDue(model.SourceThreads, 30, time.Hour)
	tick(t, queue)
	if len(store.batches) != 1 || len(store.batches[0].Input.Targets) != 25 {
		t.Fatalf("batches = %v", store.batches)
	}
}
