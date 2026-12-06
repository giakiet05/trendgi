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
	h := newHarnessWith(t, &model.ProcessingParameters{MinClusterSize: 100, Seed: 42, Detection: &model.DetectionParameters{ZThreshold: 6, BaselineMode: "share"}})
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
	updated, err := h.service.UpdateConfig(ctx, 1, map[string]any{"min_cluster_size": 120.0, "detection.z_threshold": 7.0}, "fewer tiny topics")
	if err != nil || updated.Revision != 2 || updated.Parameters.MinClusterSize != 120 || updated.Note != "fewer tiny topics" {
		t.Fatalf("update: %v %+v", err, updated)
	}
	same, err := h.service.UpdateConfig(ctx, 2, map[string]any{"min_cluster_size": 120.0}, "")
	if err != nil || same.Revision != 2 || len(store.history) != 1 || len(store.history[0].Changes) != 2 {
		t.Fatalf("no-op update must not add a revision: %v %+v %+v", err, same, store.history)
	}
	run, _, err := h.service.CreateRun(ctx, "01900000-0000-7000-8000-0000000000a1", model.KindIngest, nil, nil)
	if err != nil || run.Parameters == nil || run.Parameters.MinClusterSize != 120 || run.Parameters.Detection.ZThreshold != 7 {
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

func TestWithEnvironmentFillsNewFieldsAndScore(t *testing.T) {
	weight, alpha, topicShare, lexCos, sourceShare := 0.2, 0.01, 0.25, 0.30, 0.5
	dropRemnant := int64(15)
	env := model.ProcessingParameters{ComposeRecipe: "v3", KeywordReviewMode: "LLM_ASSISTED", ClusteringMethod: "valley_carve",
		Reduction: "umap", BurstMode: "off", BurstAlpha: &alpha, TopicMatchMinTopicShare: &topicShare,
		TopicJoinMinLexCos: &lexCos, TopicGuardDropRemnantBelow: &dropRemnant, SourceMaxShare: &sourceShare, Score: model.ScoreParameters{WE: &weight}}
	stored := model.ProcessingParameters{KeywordReviewMode: "MANUAL", MinClusterSize: 80}
	got := withEnvironment(stored, env)
	if got.ComposeRecipe != "v3" || got.KeywordReviewMode != "MANUAL" || got.ClusteringMethod != "valley_carve" ||
		got.Reduction != "umap" || got.BurstAlpha == nil || got.TopicMatchMinTopicShare == nil ||
		got.TopicJoinMinLexCos == nil || got.TopicGuardDropRemnantBelow == nil || got.SourceMaxShare == nil || *got.SourceMaxShare != 0.5 ||
		got.Score.WE == nil || got.MinClusterSize != 80 {
		t.Fatalf("got %+v", got)
	}
}

// TestWithEnvironmentFillsValleyCarveBlock gives a configuration seeded before v0.9.7 the environment's
// valley_carve block (ADR-0048) as a copy, and never overrides a stored block.
func TestWithEnvironmentFillsValleyCarveBlock(t *testing.T) {
	block := model.DefaultValleyCarveParameters()
	block.MinTopicSize = 50
	env := model.ProcessingParameters{ValleyCarve: &block}
	got := withEnvironment(model.ProcessingParameters{}, env)
	if got.ValleyCarve == nil || got.ValleyCarve.MinTopicSize != 50 || got.ValleyCarve == env.ValleyCarve {
		t.Fatalf("missing block must be copied from the environment: %+v", got.ValleyCarve)
	}
	stored := model.DefaultValleyCarveParameters()
	stored.MinTopicSize = 30
	kept := withEnvironment(model.ProcessingParameters{ValleyCarve: &stored}, env)
	if kept.ValleyCarve.MinTopicSize != 30 {
		t.Fatalf("a stored block must win over the environment: %+v", kept.ValleyCarve)
	}
}
