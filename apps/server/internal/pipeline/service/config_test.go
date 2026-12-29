package service

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// memoryConfig is an in-memory ConfigStore.
type memoryConfig struct {
	config  *model.ProcessingConfig
	history []model.ConfigRevision
	err     error
}

// Current seeds the defaults on first read like the Mongo store.
func (m *memoryConfig) Current(_ context.Context, defaults model.ProcessingParameters, now time.Time) (model.ProcessingConfig, error) {
	if m.err != nil {
		return model.ProcessingConfig{}, m.err
	}
	if m.config == nil {
		m.config = &model.ProcessingConfig{Revision: 1, Parameters: defaults, UpdatedAt: now}
	}
	return *m.config, nil
}

// Update applies a compare-and-set on the revision.
func (m *memoryConfig) Update(_ context.Context, expected int64, next model.ProcessingConfig, entry model.ConfigRevision) error {
	if m.config.Revision != expected {
		return model.ErrConfigRevisionConflict
	}
	m.config = &next
	m.history = append([]model.ConfigRevision{entry}, m.history...)
	return nil
}

// History returns stored revisions newest first.
func (m *memoryConfig) History(context.Context, int64) ([]model.ConfigRevision, error) {
	return m.history, m.err
}

// configHarness enables processing with a config store.
func configHarness(t *testing.T) (*harness, *memoryConfig) {
	t.Helper()
	h := newHarnessWith(t, processingParameters())
	store := &memoryConfig{}
	h.service.options.Config = store
	return h, store
}

// TestConfigSeedsUpdatesAndFeedsNewRuns checks seeding, compare-and-set, history and the run snapshot.
func TestConfigSeedsUpdatesAndFeedsNewRuns(t *testing.T) {
	h, store := configHarness(t)
	ctx := context.Background()
	current, err := h.service.GetConfig(ctx)
	if err != nil || current.Revision != 1 || current.Parameters.MinClusterSize != 100 {
		t.Fatalf("seed: %v %+v", err, current)
	}
	if _, err := h.service.UpdateConfig(ctx, 2, map[string]any{"min_cluster_size": 120.0}, ""); !errors.Is(err, model.ErrConfigRevisionConflict) {
		t.Fatalf("stale revision: %v", err)
	}
	var validation *model.ValidationError
	if _, err := h.service.UpdateConfig(ctx, 1, map[string]any{"min_cluster_size": 1.0}, ""); !errors.As(err, &validation) {
		t.Fatalf("out of range: %v", err)
	}
	updated, err := h.service.UpdateConfig(ctx, 1, map[string]any{"min_cluster_size": 120.0, "trend.open_min_posts": 70.0}, "fewer tiny topics")
	if err != nil || updated.Revision != 2 || updated.Parameters.MinClusterSize != 120 || updated.Note != "fewer tiny topics" {
		t.Fatalf("update: %v %+v", err, updated)
	}
	same, err := h.service.UpdateConfig(ctx, 2, map[string]any{"min_cluster_size": 120.0}, "")
	if err != nil || same.Revision != 2 || len(store.history) != 1 || len(store.history[0].Changes) != 2 {
		t.Fatalf("no-op update must not add a revision: %v %+v %+v", err, same, store.history)
	}
	run, _, err := h.service.CreateRun(ctx, "01900000-0000-7000-8000-0000000000a1", model.KindIngest, nil, nil)
	if err != nil || run.Parameters == nil || run.Parameters.MinClusterSize != 120 || run.Parameters.Trend.OpenMinPosts != 70 {
		t.Fatalf("new run must snapshot the stored config: %v %+v", err, run.Parameters)
	}
	history, err := h.service.ConfigHistory(ctx)
	if err != nil || len(history) != 1 || history[0].Revision != 2 {
		t.Fatalf("history: %v %+v", err, history)
	}
}

// TestRunOverridesApplyToOneRunOnly checks per-run overrides and their validation.
func TestRunOverridesApplyToOneRunOnly(t *testing.T) {
	h, store := configHarness(t)
	ctx := context.Background()
	var validation *model.ValidationError
	if _, _, err := h.service.CreateRunWithOverrides(ctx, "01900000-0000-7000-8000-0000000000b1", model.KindIngest, nil, nil, map[string]any{"seed": -1.0}); !errors.As(err, &validation) {
		t.Fatalf("invalid override: %v", err)
	}
	run, _, err := h.service.CreateRunWithOverrides(ctx, "01900000-0000-7000-8000-0000000000b2", model.KindIngest, nil, nil, map[string]any{"seed": 7.0})
	if err != nil || run.Parameters.Seed != 7 {
		t.Fatalf("override: %v %+v", err, run.Parameters)
	}
	if run.ConfigRevision != 1 || len(run.Overrides) != 1 || run.Overrides[0].Key != "seed" || run.Overrides[0].Before != 42.0 || run.Overrides[0].After != 7.0 {
		t.Fatalf("the run must record the config revision and its overrides: rev=%d %+v", run.ConfigRevision, run.Overrides)
	}
	plain, _, err := h.service.CreateRunWithOverrides(ctx, "01900000-0000-7000-8000-0000000000b3", model.KindIngest, nil, nil, nil)
	if err == nil && (plain.ConfigRevision != 1 || len(plain.Overrides) != 0) {
		t.Fatalf("a run without overrides records only the revision: %+v", plain)
	}
	if store.config.Parameters.Seed != 42 || store.config.Revision != 1 {
		t.Fatalf("overrides must not change the stored config: %+v", store.config)
	}
}

// TestConfigNeedsProcessing reports processing as not configured when it is off.
func TestConfigNeedsProcessing(t *testing.T) {
	h := newHarness(t)
	h.service.options.Config = &memoryConfig{}
	if _, err := h.service.GetConfig(context.Background()); !errors.Is(err, model.ErrProcessingNotConfigured) {
		t.Fatalf("expected ErrProcessingNotConfigured, got %v", err)
	}
	if _, _, err := h.service.CreateRunWithOverrides(context.Background(), "01900000-0000-7000-8000-0000000000c1", model.KindIngest, nil, nil, map[string]any{"seed": 1.0}); !errors.Is(err, model.ErrProcessingNotConfigured) {
		t.Fatalf("overrides without processing: %v", err)
	}
}

// TestConfigGetsRulesAddedLater fills the review rules of a configuration stored before they existed, and keeps edits.
func TestConfigGetsRulesAddedLater(t *testing.T) {
	h, store := configHarness(t)
	parameters := model.DefaultProcessingParameters()
	parameters.Review, parameters.Trend.EmergingRuns, parameters.MinClusterSize = model.ReviewParameters{}, 0, 50
	parameters.Matching.RegroupLeftovers, parameters.Matching.RegroupMinClusterSize = "", 0
	parameters.Matching.StickyMinClusterShare, parameters.Matching.StickyMinProbability, parameters.Facets = 0, 0, model.FacetParameters{}
	parameters.Writing, parameters.Documents = model.WritingParameters{}, model.DocumentParameters{}
	store.config = &model.ProcessingConfig{Revision: 3, Parameters: parameters}
	current, err := h.service.GetConfig(context.Background())
	if err != nil || current.Revision != 3 || current.Parameters.MinClusterSize != 50 || current.Parameters.Trend.EmergingRuns != 4 ||
		current.Parameters.Review != model.DefaultProcessingParameters().Review || current.Parameters.Matching != model.DefaultProcessingParameters().Matching ||
		current.Parameters.Facets != model.DefaultProcessingParameters().Facets || current.Parameters.Writing != model.DefaultProcessingParameters().Writing ||
		current.Parameters.Documents != model.DefaultProcessingParameters().Documents {
		t.Fatalf("config = %+v, %v", current, err)
	}
	current, err = h.service.UpdateConfig(context.Background(), 3, map[string]any{"review.check_matter": "off", "facets.max_facets": 5.0, "writing.topic_effort": "low", "matching.sticky_min_cluster_share": 1.0}, "")
	if err != nil || current.Parameters.Review.CheckMatter != "off" || current.Parameters.Review.MergeDuplicates != "on" ||
		current.Parameters.Facets.MaxFacets != 5 || current.Parameters.Writing != (model.WritingParameters{TopicEffort: "low", FacetEffort: "none"}) || current.Parameters.Facets.Enabled != "on" || current.Parameters.Matching.StickyMinClusterShare != 1 {
		t.Fatalf("switched off = %+v, %v", current.Parameters.Review, err)
	}
}

// TestRetiredConfigIsUpgradedOnce replaces a pre-overhaul configuration with the new rules and records it in the history.
func TestRetiredConfigIsUpgradedOnce(t *testing.T) {
	h, store := configHarness(t)
	ctx := context.Background()
	store.config = &model.ProcessingConfig{Revision: 11, Parameters: model.ProcessingParameters{MinClusterSize: 30, ComposeRecipe: "v3", DataSources: []string{"news"}}}
	for range 2 {
		current, err := h.service.GetConfig(ctx)
		if err != nil || current.Revision != 12 || current.Parameters.IsRetired() || current.Parameters.MinClusterSize != 100 ||
			current.Parameters.ComposeRecipe != "v3" || len(current.Parameters.DataSources) != 1 {
			t.Fatalf("upgrade: %+v %v", current, err)
		}
	}
	if len(store.history) != 1 || store.history[0].Revision != 12 || store.history[0].Note == "" {
		t.Fatalf("history: %+v", store.history)
	}
}
