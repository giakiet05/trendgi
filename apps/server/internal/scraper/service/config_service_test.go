package service

import (
	"context"
	"errors"
	"math"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/scraper/model"
)

// fakeConfigRepository records calls without reproducing persistence behavior.
type fakeConfigRepository struct {
	config       model.ScraperConfig
	err          error
	findCalls    int
	replaceCalls int
	ctx          context.Context
	source       model.Source
	revision     int64
	replacement  model.ConfigReplacement
}

// FindBySource records the lookup and returns the configured result or error.
func (r *fakeConfigRepository) FindBySource(ctx context.Context, source model.Source) (model.ScraperConfig, error) {
	r.findCalls++
	r.ctx, r.source = ctx, source
	return r.config, r.err
}

// Replace records the replacement and returns the configured result or error.
func (r *fakeConfigRepository) Replace(ctx context.Context, source model.Source, revision int64, replacement model.ConfigReplacement) (model.ScraperConfig, error) {
	r.replaceCalls++
	r.ctx, r.source, r.revision, r.replacement = ctx, source, revision, replacement
	return r.config, r.err
}

// TestNewConfigServiceRejectsNilRepository verifies constructor validation.
func TestNewConfigServiceRejectsNilRepository(t *testing.T) {
	if _, err := NewConfigService(nil); err == nil {
		t.Fatal("expected an error for a nil repository")
	}
}

// TestConfigServiceRejectsUnsupportedSource verifies that invalid sources never reach storage.
func TestConfigServiceRejectsUnsupportedSource(t *testing.T) {
	for _, source := range []model.Source{"", "instagram", "Threads"} {
		t.Run(string(source), func(t *testing.T) {
			repository := &fakeConfigRepository{}
			service := newTestConfigService(t, repository)
			if _, err := service.GetConfig(context.Background(), source); !errors.Is(err, model.ErrScraperNotFound) {
				t.Fatalf("expected scraper not found from get, got %v", err)
			}
			if _, err := service.ReplaceConfig(context.Background(), source, 1, validTestReplacement()); !errors.Is(err, model.ErrScraperNotFound) {
				t.Fatalf("expected scraper not found from replace, got %v", err)
			}
			if repository.findCalls != 0 || repository.replaceCalls != 0 {
				t.Fatal("unsupported source reached the repository")
			}
		})
	}
}

// TestConfigServiceReturnsPersistedConfig verifies values, source, revision, and context propagation.
func TestConfigServiceReturnsPersistedConfig(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()

	expected := model.ScraperConfig{
		Source: model.SourceThreads, IsEnabled: true, Schedule: validTestReplacement().Schedule,
		Revision: 4, CreatedAt: time.Date(2026, 10, 28, 1, 0, 0, 0, time.UTC),
		UpdatedAt: time.Date(2026, 10, 30, 1, 0, 0, 0, time.UTC),
	}
	repository := &fakeConfigRepository{config: expected}
	service := newTestConfigService(t, repository)

	actual, err := service.GetConfig(ctx, model.SourceThreads)
	if err != nil || !reflect.DeepEqual(actual, expected) {
		t.Fatalf("expected persisted config, got %#v, error %v", actual, err)
	}
	if repository.findCalls != 1 || repository.ctx != ctx || repository.source != model.SourceThreads {
		t.Fatal("get did not pass context and source to the repository")
	}

	replacement := validTestReplacement()
	replacement.RuntimeOverrides = &model.RuntimeOverrides{SeedItemLimit: testPointer(100)}
	actual, err = service.ReplaceConfig(ctx, model.SourceThreads, 3, replacement)
	if err != nil || !reflect.DeepEqual(actual, expected) {
		t.Fatalf("expected persisted replacement, got %#v, error %v", actual, err)
	}
	if repository.replaceCalls != 1 || repository.revision != 3 || repository.ctx != ctx || repository.source != model.SourceThreads {
		t.Fatal("replace did not pass context, source, and expected revision")
	}
	if !reflect.DeepEqual(repository.replacement, replacement) {
		t.Fatalf("replacement changed: %#v", repository.replacement)
	}
}

// TestConfigServicePreservesRepositoryErrors verifies classification after error wrapping.
func TestConfigServicePreservesRepositoryErrors(t *testing.T) {
	for _, repositoryError := range []error{
		model.ErrScraperNotFound, model.ErrConfigRevisionConflict, context.Canceled,
		context.DeadlineExceeded, errors.New("storage unavailable"),
	} {
		t.Run(repositoryError.Error(), func(t *testing.T) {
			repository := &fakeConfigRepository{err: repositoryError}
			service := newTestConfigService(t, repository)
			if _, err := service.GetConfig(context.Background(), model.SourceThreads); !errors.Is(err, repositoryError) {
				t.Fatalf("get lost error identity: %v", err)
			}
			if _, err := service.ReplaceConfig(context.Background(), model.SourceThreads, 1, validTestReplacement()); !errors.Is(err, repositoryError) {
				t.Fatalf("replace lost error identity: %v", err)
			}
		})
	}
}

// TestReplaceConfigRejectsInvalidSchedule verifies strict input rules even when disabled.
func TestReplaceConfigRejectsInvalidSchedule(t *testing.T) {
	tests := []struct {
		name   string
		field  string
		mutate func(*model.ConfigReplacement)
	}{
		{"zero revision", "expected_revision", nil},
		{"missing timezone", "schedule.timezone", func(c *model.ConfigReplacement) { c.Schedule.Timezone = "" }},
		{"unknown timezone", "schedule.timezone", func(c *model.ConfigReplacement) { c.Schedule.Timezone = "Invalid/Timezone" }},
		{"machine timezone", "schedule.timezone", func(c *model.ConfigReplacement) { c.Schedule.Timezone = "Local" }},
		{"padded timezone", "schedule.timezone", func(c *model.ConfigReplacement) { c.Schedule.Timezone = " Asia/Ho_Chi_Minh " }},
		{"unpadded hour", "schedule.anchor_time", func(c *model.ConfigReplacement) { c.Schedule.AnchorTime = "6:00" }},
		{"invalid hour", "schedule.anchor_time", func(c *model.ConfigReplacement) { c.Schedule.AnchorTime = "24:00" }},
		{"invalid minute", "schedule.anchor_time", func(c *model.ConfigReplacement) { c.Schedule.AnchorTime = "06:60" }},
		{"seconds", "schedule.anchor_time", func(c *model.ConfigReplacement) { c.Schedule.AnchorTime = "06:00:00" }},
		{"missing anchor", "schedule.anchor_time", func(c *model.ConfigReplacement) { c.Schedule.AnchorTime = "" }},
		{"zero interval", "schedule.interval_minutes", func(c *model.ConfigReplacement) { c.Schedule.IntervalMinutes = 0 }},
		{"negative interval", "schedule.interval_minutes", func(c *model.ConfigReplacement) { c.Schedule.IntervalMinutes = -1 }},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			replacement := validTestReplacement()
			replacement.IsEnabled, replacement.Schedule.IsEnabled = false, false
			revision := int64(1)
			if test.mutate == nil {
				revision = 0
			} else {
				test.mutate(&replacement)
			}
			requireInvalidReplacement(t, model.SourceThreads, revision, replacement, test.field)
		})
	}
}

// TestReplaceConfigScheduleScope accepts every scope a source supports, including the empty legacy
// value, and rejects unknown scopes and News keywords.
func TestReplaceConfigScheduleScope(t *testing.T) {
	for _, scope := range []model.RunTargetScope{"", model.RunTargetsAll, model.RunTargetsSeeds, model.RunTargetsKeywords} {
		t.Run("threads/"+string(scope), func(t *testing.T) {
			repository := &fakeConfigRepository{}
			replacement := validTestReplacement()
			replacement.Schedule.TargetScope = scope
			if _, err := newTestConfigService(t, repository).ReplaceConfig(context.Background(), model.SourceThreads, 1, replacement); err != nil {
				t.Fatalf("valid scope rejected: %v", err)
			}
		})
	}
	for _, test := range []struct {
		source model.Source
		scope  model.RunTargetScope
	}{{model.SourceThreads, "BAD"}, {model.SourceNews, model.RunTargetsKeywords}} {
		t.Run(string(test.source)+"/"+string(test.scope), func(t *testing.T) {
			replacement := validTestReplacement()
			replacement.Schedule.TargetScope = test.scope
			requireInvalidReplacement(t, test.source, 1, replacement, "schedule.target_scope")
		})
	}
}

// TestReplaceConfigAcceptsOptionalOverrides verifies null, empty, and explicitly zero delays.
func TestReplaceConfigAcceptsOptionalOverrides(t *testing.T) {
	for _, overrides := range []*model.RuntimeOverrides{nil, {}, {TargetDelaySeconds: testPointer(0.0)}} {
		t.Run("threads", func(t *testing.T) {
			repository := &fakeConfigRepository{}
			service := newTestConfigService(t, repository)
			replacement := validTestReplacement()
			replacement.IsEnabled, replacement.Schedule.IsEnabled = false, false
			replacement.RuntimeOverrides = overrides
			if _, err := service.ReplaceConfig(context.Background(), model.SourceThreads, 1, replacement); err != nil {
				t.Fatalf("valid optional overrides rejected: %v", err)
			}
			if repository.replaceCalls != 1 {
				t.Fatal("expected one replacement")
			}
		})
	}
}

// TestRuntimeOverrideSourceCapabilities checks every field against the API's source allowlist.
func TestRuntimeOverrideSourceCapabilities(t *testing.T) {
	tests := []struct {
		field     string
		overrides model.RuntimeOverrides
		allowed   []model.Source
	}{
		{"download_images", model.RuntimeOverrides{DownloadImages: testPointer(false)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"fetch_transcript", model.RuntimeOverrides{FetchTranscript: testPointer(false)}, []model.Source{model.SourceTikTok, model.SourceYouTube}},
		{"seed_item_limit", model.RuntimeOverrides{SeedItemLimit: testPointer(1)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"keyword_item_limit", model.RuntimeOverrides{KeywordItemLimit: testPointer(1)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"seed_timeout_seconds", model.RuntimeOverrides{SeedTimeoutSeconds: testPointer(0.5)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"keyword_timeout_seconds", model.RuntimeOverrides{KeywordTimeoutSeconds: testPointer(0.5)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"poll_timeout_seconds", model.RuntimeOverrides{PollTimeoutSeconds: testPointer(0.5)}, []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube}},
		{"request_timeout_seconds", model.RuntimeOverrides{RequestTimeoutSeconds: testPointer(0.5)}, []model.Source{model.SourceYouTube, model.SourceNews}},
		{"target_delay_seconds", model.RuntimeOverrides{TargetDelaySeconds: testPointer(0.0)}, []model.Source{model.SourceThreads, model.SourceYouTube}},
		{"target_delay_min_seconds", model.RuntimeOverrides{TargetDelayMinSeconds: testPointer(0.0)}, []model.Source{model.SourceTikTok}},
		{"target_delay_max_seconds", model.RuntimeOverrides{TargetDelayMaxSeconds: testPointer(0.0)}, []model.Source{model.SourceTikTok}},
		{"captcha_reload_rounds", model.RuntimeOverrides{CaptchaReloadRounds: testPointer(0)}, []model.Source{model.SourceTikTok}},
		{"worker_count", model.RuntimeOverrides{WorkerCount: testPointer(1)}, []model.Source{model.SourceNews}},
		{"item_limit_per_feed", model.RuntimeOverrides{ItemLimitPerFeed: testPointer(1)}, []model.Source{model.SourceNews}},
	}
	for _, test := range tests {
		for _, source := range []model.Source{model.SourceThreads, model.SourceTikTok, model.SourceYouTube, model.SourceNews} {
			t.Run(test.field+"/"+string(source), func(t *testing.T) {
				repository := &fakeConfigRepository{}
				service := newTestConfigService(t, repository)
				replacement := validTestReplacement()
				replacement.RuntimeOverrides = &test.overrides
				allowed := false
				for _, supported := range test.allowed {
					if source == supported {
						allowed = true
					}
				}
				_, err := service.ReplaceConfig(context.Background(), source, 1, replacement)
				if allowed {
					if err != nil || repository.replaceCalls != 1 {
						t.Fatalf("supported field rejected: %v", err)
					}
				} else {
					var validationError *model.ValidationError
					if !errors.As(err, &validationError) || validationError.Field != "runtime_overrides."+test.field {
						t.Fatalf("expected unsupported field error, got %v", err)
					}
					if repository.replaceCalls != 0 {
						t.Fatal("unsupported field reached the repository")
					}
				}
			})
		}
	}
}

// TestRuntimeOverrideRejectsInvalidNumbers checks integer bounds and nonfinite values.
func TestRuntimeOverrideRejectsInvalidNumbers(t *testing.T) {
	integerFields := []struct {
		name   string
		source model.Source
		set    func(int) model.RuntimeOverrides
	}{
		{"seed_item_limit", model.SourceThreads, func(v int) model.RuntimeOverrides { return model.RuntimeOverrides{SeedItemLimit: &v} }},
		{"keyword_item_limit", model.SourceThreads, func(v int) model.RuntimeOverrides { return model.RuntimeOverrides{KeywordItemLimit: &v} }},
		{"worker_count", model.SourceNews, func(v int) model.RuntimeOverrides { return model.RuntimeOverrides{WorkerCount: &v} }},
		{"item_limit_per_feed", model.SourceNews, func(v int) model.RuntimeOverrides { return model.RuntimeOverrides{ItemLimitPerFeed: &v} }},
	}
	for _, field := range integerFields {
		for _, value := range []int{0, -1} {
			t.Run(field.name, func(t *testing.T) {
				overrides := field.set(value)
				replacement := validTestReplacement()
				replacement.RuntimeOverrides = &overrides
				requireInvalidReplacement(t, field.source, 1, replacement, "runtime_overrides."+field.name)
			})
		}
	}

	for _, value := range []int{-1, maxCaptchaReloadRounds + 1} {
		t.Run("captcha_reload_rounds", func(t *testing.T) {
			replacement := validTestReplacement()
			replacement.RuntimeOverrides = &model.RuntimeOverrides{CaptchaReloadRounds: &value}
			requireInvalidReplacement(t, model.SourceTikTok, 1, replacement, "runtime_overrides.captcha_reload_rounds")
		})
	}

	numberFields := []struct {
		name    string
		source  model.Source
		isDelay bool
		set     func(float64) model.RuntimeOverrides
	}{
		{"seed_timeout_seconds", model.SourceThreads, false, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{SeedTimeoutSeconds: &v} }},
		{"keyword_timeout_seconds", model.SourceThreads, false, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{KeywordTimeoutSeconds: &v} }},
		{"poll_timeout_seconds", model.SourceThreads, false, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{PollTimeoutSeconds: &v} }},
		{"request_timeout_seconds", model.SourceNews, false, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{RequestTimeoutSeconds: &v} }},
		{"target_delay_seconds", model.SourceThreads, true, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{TargetDelaySeconds: &v} }},
		{"target_delay_min_seconds", model.SourceTikTok, true, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{TargetDelayMinSeconds: &v} }},
		{"target_delay_max_seconds", model.SourceTikTok, true, func(v float64) model.RuntimeOverrides { return model.RuntimeOverrides{TargetDelayMaxSeconds: &v} }},
	}
	for _, field := range numberFields {
		values := []float64{-1, math.NaN(), math.Inf(1), math.Inf(-1)}
		if !field.isDelay {
			values = append(values, 0)
		}
		for _, value := range values {
			t.Run(field.name, func(t *testing.T) {
				overrides := field.set(value)
				replacement := validTestReplacement()
				replacement.RuntimeOverrides = &overrides
				requireInvalidReplacement(t, field.source, 1, replacement, "runtime_overrides."+field.name)
			})
		}
	}
}

// TestRuntimeOverrideDelayRange verifies ordering without requiring both optional fields.
func TestRuntimeOverrideDelayRange(t *testing.T) {
	for _, test := range []struct {
		name     string
		min, max *float64
		isValid  bool
	}{
		{"increasing", testPointer(1.0), testPointer(2.0), true},
		{"equal", testPointer(1.0), testPointer(1.0), true},
		{"reversed", testPointer(2.0), testPointer(1.0), false},
		{"minimum only", testPointer(1.0), nil, true},
		{"maximum only", nil, testPointer(1.0), true},
	} {
		t.Run(test.name, func(t *testing.T) {
			replacement := validTestReplacement()
			replacement.RuntimeOverrides = &model.RuntimeOverrides{TargetDelayMinSeconds: test.min, TargetDelayMaxSeconds: test.max}
			if !test.isValid {
				requireInvalidReplacement(t, model.SourceTikTok, 1, replacement, "runtime_overrides.target_delay_min_seconds")
				return
			}
			service := newTestConfigService(t, &fakeConfigRepository{})
			if _, err := service.ReplaceConfig(context.Background(), model.SourceTikTok, 1, replacement); err != nil {
				t.Fatalf("valid delay range rejected: %v", err)
			}
		})
	}
}

// requireInvalidReplacement checks error details and prevents invalid storage calls.
func requireInvalidReplacement(t *testing.T, source model.Source, revision int64, replacement model.ConfigReplacement, field string) {
	t.Helper()
	repository := &fakeConfigRepository{}
	service := newTestConfigService(t, repository)
	_, err := service.ReplaceConfig(context.Background(), source, revision, replacement)
	var validationError *model.ValidationError
	if !errors.As(err, &validationError) || validationError.Field != field {
		t.Fatalf("expected validation error for %s, got %v", field, err)
	}
	if validationError.Message == "" || !strings.HasPrefix(err.Error(), field+": ") {
		t.Fatalf("incomplete validation error: %v", err)
	}
	if repository.replaceCalls != 0 {
		t.Fatal("invalid replacement reached the repository")
	}
}

// newTestConfigService creates a service using the supplied test repository.
func newTestConfigService(t *testing.T, repository ConfigRepository) *ConfigService {
	t.Helper()
	service, err := NewConfigService(repository)
	if err != nil {
		t.Fatalf("create config service: %v", err)
	}
	return service
}

// validTestReplacement returns complete scheduling settings for service tests.
func validTestReplacement() model.ConfigReplacement {
	return model.ConfigReplacement{
		IsEnabled: true,
		Schedule: model.Schedule{
			IsEnabled: true, Timezone: "Asia/Ho_Chi_Minh",
			AnchorTime: "06:00", IntervalMinutes: 30,
		},
	}
}

// testPointer returns a pointer to an independent scalar test value.
func testPointer[T any](value T) *T {
	return &value
}

// TestReplaceScheduleKeepsParameters checks that a schedule save keeps the stored enabled state and
// runtime overrides and writes against the expected revision.
func TestReplaceScheduleKeepsParameters(t *testing.T) {
	overrides := &model.RuntimeOverrides{SeedItemLimit: testPointer(50)}
	repository := &fakeConfigRepository{config: model.ScraperConfig{Source: model.SourceThreads, IsEnabled: false, Revision: 6, RuntimeOverrides: overrides,
		Schedule: model.Schedule{IsEnabled: false, Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "00:00", IntervalMinutes: 360}}}
	schedule := model.Schedule{IsEnabled: true, Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "01:30", IntervalMinutes: 180, TargetScope: model.RunTargetsSeeds}
	if _, err := newTestConfigService(t, repository).ReplaceSchedule(context.Background(), model.SourceThreads, 6, schedule); err != nil {
		t.Fatal(err)
	}
	want := model.ConfigReplacement{IsEnabled: false, Schedule: schedule, RuntimeOverrides: overrides}
	if repository.replaceCalls != 1 || repository.revision != 6 || !reflect.DeepEqual(repository.replacement, want) {
		t.Fatalf("replace = %d at %d with %+v, want %+v", repository.replaceCalls, repository.revision, repository.replacement, want)
	}
}

// TestReplaceScheduleRejectsStaleAndInvalid checks the revision conflict and validation paths, none of which write.
func TestReplaceScheduleRejectsStaleAndInvalid(t *testing.T) {
	valid := model.Schedule{IsEnabled: true, Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "06:00", IntervalMinutes: 30}
	for _, test := range []struct {
		name     string
		source   model.Source
		revision int64
		schedule model.Schedule
		want     error
		field    string
	}{
		{name: "stale revision", source: model.SourceThreads, revision: 5, schedule: valid, want: model.ErrConfigRevisionConflict},
		{name: "unknown source", source: "instagram", revision: 6, schedule: valid, want: model.ErrScraperNotFound},
		{name: "zero revision", source: model.SourceThreads, revision: 0, schedule: valid, field: "expected_revision"},
		{name: "bad anchor", source: model.SourceThreads, revision: 6, schedule: model.Schedule{Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "6:00", IntervalMinutes: 30}, field: "schedule.anchor_time"},
		{name: "news keywords", source: model.SourceNews, revision: 6, schedule: model.Schedule{Timezone: "Asia/Ho_Chi_Minh", AnchorTime: "06:00", IntervalMinutes: 30, TargetScope: model.RunTargetsKeywords}, field: "schedule.target_scope"},
	} {
		t.Run(test.name, func(t *testing.T) {
			repository := &fakeConfigRepository{config: model.ScraperConfig{Source: test.source, Revision: 6}}
			_, err := newTestConfigService(t, repository).ReplaceSchedule(context.Background(), test.source, test.revision, test.schedule)
			if test.want != nil && !errors.Is(err, test.want) {
				t.Fatalf("err = %v, want %v", err, test.want)
			}
			var validation *model.ValidationError
			if test.field != "" && (!errors.As(err, &validation) || validation.Field != test.field) {
				t.Fatalf("err = %v, want validation of %s", err, test.field)
			}
			if repository.replaceCalls != 0 {
				t.Fatal("a rejected schedule reached Replace")
			}
		})
	}
}

// TestValidateScheduleChoicesMode accepts both modes, but never the queue for News.
func TestValidateScheduleChoicesMode(t *testing.T) {
	for _, mode := range []model.ScheduleMode{"", model.ScheduleModeQueue, model.ScheduleModeSlots} {
		if err := validateScheduleChoices(model.SourceTikTok, model.Schedule{Mode: mode}); err != nil {
			t.Fatalf("tiktok %q: %v", mode, err)
		}
	}
	for source, mode := range map[model.Source]model.ScheduleMode{model.SourceNews: model.ScheduleModeQueue, model.SourceTikTok: "queue"} {
		if err := validateScheduleChoices(source, model.Schedule{Mode: mode}); err == nil {
			t.Fatalf("%s accepted %q", source, mode)
		}
	}
}
