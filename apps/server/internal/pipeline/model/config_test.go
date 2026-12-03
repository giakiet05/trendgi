package model

import (
	"errors"
	"testing"
)

// deployDefaults mirrors deploy/compose.yaml so the form ranges are known to accept today's values.
func deployDefaults() ProcessingParameters {
	joinOverlap, joinCos, joinLexCos, topicShare := 0.5, 0.55, 0.30, 0.25
	guardItems, guardShare, guardTrend, guardDrop := int64(30), 0.3, int64(0), int64(15)
	burstAlpha, burstWindow := 0.01, int64(48)
	return ProcessingParameters{EmbeddingProfile: "e5-large", KeywordReviewMode: "LLM_ASSISTED", ComposeRecipe: "v3", ClusteringMethod: "valley_carve", Reduction: "umap", BurstMode: "off", BurstAlpha: &burstAlpha, BurstWindowHours: &burstWindow, TopicMatchMinTopicShare: &topicShare, TopicJoinMinOverlap: &joinOverlap, TopicJoinMinCos: &joinCos, TopicJoinMinLexCos: &joinLexCos, TopicGuardMinItems: &guardItems, TopicGuardMinShare: &guardShare, TopicGuardTrendMinItems: &guardTrend, TopicGuardDropRemnantBelow: &guardDrop, MaxItemAgeHours: 720, ClusterWindowHours: 168, TrendWindowHours: 6, BaselineWindows: 12, MinClusterSize: 100,
		MinSamples: 5, UMAPNeighbors: 10, UMAPComponents: 5, Seed: 42, TopicMatchThreshold: 0.75, TopicMatchMode: "shared_items", TopicMatchMinOverlap: 0.2,
		Lifecycle: LifecycleParameters{MinItemsEnoughData: 10, MinChannelsSpread: 3, ChangeRatio: 1.5, StableObservations: 3, FallingWindowsToEnd: 2,
			Mode: "v2", DipRatio: 0.67, RiseRatio: 1.5, EndFactor: 2, EndPeakFraction: 0.15, CandidateMaxHours: 24, ReviveDays: 7},
		Detection: &DetectionParameters{ZThreshold: 6, MinItems: 10, MinChannels: 3, BaselineDays: 3, MinBaselineTotal: 50, BaselineMode: "share",
			GeneralScope: "block", GeneralZThreshold: 10, GeneralEndAnalyses: 2, ContainerRule: "latest", ContainerMinProbability: 0.7, ContainerMinStreak: 2}}
}

// TestDeployDefaultsAreValid re-applies every current value, which must pass validation and change nothing.
func TestDeployDefaultsAreValid(t *testing.T) {
	values, err := ConfigValues(deployDefaults())
	if err != nil {
		t.Fatal(err)
	}
	if len(values) != len(ConfigFields) {
		t.Fatalf("expected %d values, got %d", len(ConfigFields), len(values))
	}
	for key, value := range values {
		if value == nil {
			t.Errorf("%s has no value in the deploy defaults", key)
		}
	}
	next, changes, err := ApplyConfigChanges(deployDefaults(), values)
	if err != nil || len(changes) != 0 {
		t.Fatalf("defaults must be valid and unchanged: %v %+v", err, changes)
	}
	if next.Detection.ZThreshold != 6 || next.Lifecycle.ReviveDays != 7 || next.TopicMatchMode != "shared_items" {
		t.Fatalf("round trip lost values: %+v", next)
	}
}

// TestApplyConfigChanges covers changes, nested keys, untouched fields and every rejection.
func TestApplyConfigChanges(t *testing.T) {
	coverage := deployDefaults()
	next, changes, err := ApplyConfigChanges(coverage, map[string]any{"detection.z_threshold": 7.5, "min_cluster_size": 120.0, "lifecycle.mode": "v1", "seed": 42.0})
	if err != nil {
		t.Fatal(err)
	}
	if next.Detection.ZThreshold != 7.5 || next.MinClusterSize != 120 || next.Lifecycle.Mode != "v1" || next.Detection.MinItems != 10 || next.Lifecycle.DipRatio != 0.67 {
		t.Fatalf("unexpected parameters %+v %+v", next, next.Detection)
	}
	if len(changes) != 3 || changes[0].Key != "detection.z_threshold" || changes[0].Before != 6.0 || changes[0].After != 7.5 {
		t.Fatalf("unexpected changes %+v", changes)
	}
	if coverage.Detection.ZThreshold != 6 {
		t.Fatal("the input parameters must not be modified")
	}
	for name, change := range map[string]map[string]any{
		"unknown key":   {"score.n_star": 5.0},
		"out of range":  {"detection.z_threshold": 0.1},
		"not integer":   {"min_cluster_size": 10.5},
		"not a number":  {"min_samples": "5"},
		"unknown enum":  {"detection.general_scope": "maybe"},
		"enum not text": {"lifecycle.mode": 2.0},
	} {
		var validation *ValidationError
		if _, _, err := ApplyConfigChanges(deployDefaults(), change); !errors.As(err, &validation) {
			t.Errorf("%s: expected ValidationError, got %v", name, err)
		}
	}
}

// TestContainerRuleChanges switches the container rule of plan v0.8 V8 and rejects values outside its range.
func TestContainerRuleChanges(t *testing.T) {
	next, changes, err := ApplyConfigChanges(deployDefaults(), map[string]any{"detection.container_rule": "confident", "detection.container_min_probability": 0.8})
	if err != nil {
		t.Fatal(err)
	}
	if next.Detection.ContainerRule != "confident" || next.Detection.ContainerMinProbability != 0.8 || next.Detection.ContainerMinStreak != 2 || len(changes) != 2 {
		t.Fatalf("unexpected parameters %+v changes %+v", next.Detection, changes)
	}
	for name, change := range map[string]map[string]any{
		"unknown rule":      {"detection.container_rule": "maybe"},
		"low probability":   {"detection.container_min_probability": 0.3},
		"fractional streak": {"detection.container_min_streak": 1.5},
	} {
		var validation *ValidationError
		if _, _, err := ApplyConfigChanges(deployDefaults(), change); !errors.As(err, &validation) {
			t.Errorf("%s: expected a validation error, got %v", name, err)
		}
	}
}
