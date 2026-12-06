package model

import (
	"encoding/json"
	"errors"
	"reflect"
	"slices"
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// deployDefaults mirrors deploy/compose.yaml so the form ranges are known to accept today's values.
func deployDefaults() ProcessingParameters {
	joinOverlap, joinCos, joinLexCos, topicShare := 0.5, 0.55, 0.30, 0.25
	guardItems, guardShare, guardTrend, guardDrop := int64(30), 0.3, int64(0), int64(15)
	burstAlpha, burstWindow, sourceShare := 0.01, int64(48), 0.5
	return ProcessingParameters{SourceMaxShare: &sourceShare, EmbeddingProfile: "e5-large", KeywordReviewMode: "LLM_ASSISTED", ComposeRecipe: "v3", ClusteringMethod: "valley_carve", Reduction: "umap", BurstMode: "off", BurstAlpha: &burstAlpha, BurstWindowHours: &burstWindow, TopicMatchMinTopicShare: &topicShare, TopicJoinMinOverlap: &joinOverlap, TopicJoinMinCos: &joinCos, TopicJoinMinLexCos: &joinLexCos, TopicGuardMinItems: &guardItems, TopicGuardMinShare: &guardShare, TopicGuardTrendMinItems: &guardTrend, TopicGuardDropRemnantBelow: &guardDrop, MaxItemAgeHours: 720, ClusterWindowHours: 168, TrendWindowHours: 6, BaselineWindows: 12, MinClusterSize: 100,
		MinSamples: 5, UMAPNeighbors: 10, UMAPComponents: 5, Seed: 42, TopicMatchThreshold: 0.75, TopicMatchMode: "shared_items", TopicMatchMinOverlap: 0.2,
		Lifecycle: LifecycleParameters{MinItemsEnoughData: 10, MinChannelsSpread: 3, ChangeRatio: 1.5, StableObservations: 3, FallingWindowsToEnd: 2,
			Mode: "v2", DipRatio: 0.67, RiseRatio: 1.5, EndFactor: 2, EndPeakFraction: 0.15, CandidateMaxHours: 24, ReviveDays: 7},
		Detection: &DetectionParameters{ZThreshold: 6, MinItems: 10, MinChannels: 3, BaselineDays: 3, MinBaselineTotal: 50, BaselineMode: "share",
			GeneralScope: "block", GeneralZThreshold: 10, GeneralEndAnalyses: 2, ContainerRule: "latest", ContainerMinProbability: 0.7, ContainerMinStreak: 2}}
}

// TestAnalysisAndDataOverrides validates the execution modes and BSON-compatible source selections.
func TestAnalysisAndDataOverrides(t *testing.T) {
	t.Parallel()
	for _, mode := range []string{"none", "topics_only", "full"} {
		next, _, err := ApplyConfigChanges(deployDefaults(), map[string]any{"analysis_mode": mode, "discovery_scope": "seed_only"})
		if err != nil || next.AnalysisMode != mode || next.DiscoveryScope != "seed_only" {
			t.Fatalf("mode %s: %+v %v", mode, next, err)
		}
	}
	for _, sources := range []any{[]string{"threads", "news"}, []any{"news", "threads"}, bson.A{"threads", "news"}} {
		next, changes, err := ApplyConfigChanges(deployDefaults(), map[string]any{"data_sources": sources})
		if err != nil || !reflect.DeepEqual(next.DataSources, []string{"news", "threads"}) || len(changes) != 1 {
			t.Fatalf("source normalization: %+v %+v %v", next.DataSources, changes, err)
		}
		if _, noop, err := ApplyConfigChanges(next, map[string]any{"data_sources": []any{"threads", "news"}}); err != nil || len(noop) != 0 {
			t.Fatalf("reordered sources must be a no-op: %+v %v", noop, err)
		}
		if _, changed, err := ApplyConfigChanges(next, map[string]any{"data_sources": []string{"youtube"}}); err != nil || len(changed) != 1 ||
			!reflect.DeepEqual(changed[0].Before, []any{"news", "threads"}) || !reflect.DeepEqual(changed[0].After, []string{"youtube"}) {
			t.Fatalf("list differences: %+v %v", changed, err)
		}
	}
	for name, changes := range map[string]map[string]any{
		"unknown mode": {"analysis_mode": "off"}, "null mode": {"analysis_mode": nil},
		"unknown scope": {"discovery_scope": "keywords"}, "null scope": {"discovery_scope": nil},
		"empty sources": {"data_sources": []any{}}, "null sources": {"data_sources": nil},
		"scalar sources": {"data_sources": "news"}, "unknown source": {"data_sources": []any{"reddit"}},
		"non-string source": {"data_sources": bson.A{"news", 1}},
		"duplicate source":  {"data_sources": []string{"news", "news"}},
	} {
		var validation *ValidationError
		if _, _, err := ApplyConfigChanges(deployDefaults(), changes); !errors.As(err, &validation) {
			t.Errorf("%s: expected validation error, got %v", name, err)
		}
	}
}

// TestLegacyExecutionDefaultsAreConcrete makes old config documents render the effective full/all defaults in the editor.
func TestLegacyExecutionDefaultsAreConcrete(t *testing.T) {
	t.Parallel()
	values, err := ConfigValues(ProcessingParameters{})
	if err != nil || values["analysis_mode"] != "full" || values["discovery_scope"] != "all" ||
		!reflect.DeepEqual(values["data_sources"], []string{"threads", "tiktok", "youtube", "news", "facebook"}) {
		t.Fatalf("legacy defaults: %+v %v", values, err)
	}
}

// TestBacktestSnapshotBSONRoundtrip preserves the frozen nested parameters and configuration provenance in MongoDB shapes.
func TestBacktestSnapshotBSONRoundtrip(t *testing.T) {
	t.Parallel()
	parameters, applied, err := ApplyConfigChanges(deployDefaults(), map[string]any{"analysis_mode": "none", "data_sources": []string{"threads", "news"}})
	if err != nil {
		t.Fatal(err)
	}
	series := BacktestSeries{ID: "snapshot", Parameters: &parameters, ConfigRevision: 9, Overrides: applied}
	data, err := bson.Marshal(series)
	if err != nil {
		t.Fatal(err)
	}
	var stored BacktestSeries
	if err := bson.Unmarshal(data, &stored); err != nil {
		t.Fatal(err)
	}
	if stored.ConfigRevision != 9 || !reflect.DeepEqual(stored.Parameters, series.Parameters) || len(stored.Overrides) != 2 ||
		stored.Overrides[1].Key != "data_sources" {
		t.Fatalf("BSON snapshot lost parameters or provenance: %+v", stored)
	}
	if got := CloneConfigChanges(stored.Overrides)[1].After; !reflect.DeepEqual(got, []any{"news", "threads"}) {
		t.Fatalf("BSON provenance lost source list: %+v", got)
	}
}

// TestBacktestOverrideBSONRoundtrip keeps numeric and source-list overrides valid after MongoDB storage.
func TestBacktestOverrideBSONRoundtrip(t *testing.T) {
	t.Parallel()
	data, err := bson.Marshal(BacktestSeries{ParameterOverrides: map[string]any{"data_sources": []string{"threads", "news"}, "min_cluster_size": int64(25)}})
	if err != nil {
		t.Fatal(err)
	}
	var stored BacktestSeries
	if err := bson.Unmarshal(data, &stored); err != nil {
		t.Fatal(err)
	}
	next, changes, err := ApplyConfigChanges(deployDefaults(), NormalizeConfigValues(stored.ParameterOverrides))
	if err != nil || next.MinClusterSize != 25 || !reflect.DeepEqual(next.DataSources, []string{"news", "threads"}) || len(changes) != 2 {
		t.Fatalf("BSON overrides: %+v %+v %v", next, changes, err)
	}
}

// TestProcessingSnapshotCopiesNestedValues verifies independent configuration snapshots and override provenance lists.
func TestProcessingSnapshotCopiesNestedValues(t *testing.T) {
	t.Parallel()
	original := deployDefaults()
	original.DataSources = []string{"news"}
	snapshot, err := CloneProcessingParameters(original)
	if err != nil {
		t.Fatal(err)
	}
	snapshot.Detection.ZThreshold = 99
	*snapshot.BurstAlpha = 0.1
	snapshot.DataSources[0] = "threads"
	if original.Detection.ZThreshold != 6 || *original.BurstAlpha != 0.01 || original.DataSources[0] != "news" {
		t.Fatal("snapshot shares mutable values with its input")
	}
	changes := []ConfigChange{{Key: "data_sources", Before: []string{"news"}, After: []any{"threads"}}}
	copied := CloneConfigChanges(changes)
	copied[0].Before.([]any)[0] = "youtube"
	copied[0].After.([]any)[0] = "facebook"
	if changes[0].Before.([]string)[0] != "news" || changes[0].After.([]any)[0] != "threads" {
		t.Fatal("provenance shares mutable lists with its input")
	}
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

// TestSourceShareCapIsEditable lets the form set the per-source share cap (ADR-0045), turn it off with 1 and
// rejects shares below 0.2.
func TestSourceShareCapIsEditable(t *testing.T) {
	t.Parallel()
	values, err := ConfigValues(deployDefaults())
	if err != nil || values["source_max_share"] != 0.5 {
		t.Fatalf("form value: %+v %v", values["source_max_share"], err)
	}
	next, changes, err := ApplyConfigChanges(deployDefaults(), map[string]any{"source_max_share": 1.0})
	if err != nil || next.SourceMaxShare == nil || *next.SourceMaxShare != 1 || len(changes) != 1 {
		t.Fatalf("turn off: %+v %+v %v", next.SourceMaxShare, changes, err)
	}
	var validation *ValidationError
	for _, value := range []any{0.1, 1.5, "half", nil} {
		if _, _, err := ApplyConfigChanges(deployDefaults(), map[string]any{"source_max_share": value}); !errors.As(err, &validation) {
			t.Errorf("%v: expected validation error, got %v", value, err)
		}
	}
}

// TestValleyCarveFieldsFollowTheMethod checks the method-scoped fields of ADR-0048: valley_carve fields cover the
// whole worker block with its defaults, HDBSCAN-only fields are scoped to hdbscan, and shared fields are not scoped.
func TestValleyCarveFieldsFollowTheMethod(t *testing.T) {
	t.Parallel()
	defaults, err := json.Marshal(DefaultValleyCarveParameters())
	if err != nil {
		t.Fatal(err)
	}
	var block map[string]any
	if err := json.Unmarshal(defaults, &block); err != nil {
		t.Fatal(err)
	}
	if len(ValleyCarveFields) != 32 || len(block) != 32 {
		t.Fatalf("expected 32 valley_carve fields and parameters, got %d and %d", len(ValleyCarveFields), len(block))
	}
	values, err := ConfigValues(deployDefaults())
	if err != nil {
		t.Fatal(err)
	}
	for _, f := range ValleyCarveFields {
		name := strings.TrimPrefix(f.Key, "valley_carve.")
		if f.Group != "clustering" || f.Subgroup == "" || f.VisibleWhen["clustering_method"] != "valley_carve" {
			t.Errorf("%s: group %q subgroup %q visible_when %v", f.Key, f.Group, f.Subgroup, f.VisibleWhen)
		}
		if _, err := checkValue(f, block[name]); err != nil || values[f.Key] != block[name] {
			t.Errorf("%s: default %v must be in range and shown for old snapshots (got %v): %v", f.Key, block[name], values[f.Key], err)
		}
	}
	hdbscan := []string{"min_cluster_size", "min_samples", "umap_neighbors", "umap_components", "reduction", "burst_mode", "burst_alpha", "burst_window_hours"}
	for _, f := range ConfigFields {
		want := ""
		if slices.Contains(hdbscan, f.Key) {
			want = "hdbscan"
		} else if strings.HasPrefix(f.Key, "valley_carve.") {
			want = "valley_carve"
		}
		if f.VisibleWhen["clustering_method"] != want {
			t.Errorf("%s: visible_when %v, want clustering_method=%q", f.Key, f.VisibleWhen, want)
		}
	}
	legacy, err := ConfigValues(ProcessingParameters{})
	if err != nil || legacy["clustering_method"] != "hdbscan" {
		t.Fatalf("an unset method must read as the worker default hdbscan: %v %v", legacy["clustering_method"], err)
	}
}

// TestHiddenFieldsKeepTheirValues switches the method without losing the other method's values, and validates
// valley_carve values like any field.
func TestHiddenFieldsKeepTheirValues(t *testing.T) {
	t.Parallel()
	start := deployDefaults()
	tuned, changes, err := ApplyConfigChanges(start, map[string]any{"valley_carve.min_topic_size": 50.0, "valley_carve.graph_mode": "mutual_snn"})
	if err != nil || len(changes) != 2 || tuned.ValleyCarve == nil || tuned.ValleyCarve.MinTopicSize != 50 ||
		tuned.ValleyCarve.GraphMode != "mutual_snn" || tuned.ValleyCarve.K != 20 || tuned.ValleyCarve.FragmentMinEmb != 0.79 {
		t.Fatalf("partial valley_carve change must keep the other defaults: %+v %+v %v", tuned.ValleyCarve, changes, err)
	}
	if changes[1].Key != "valley_carve.min_topic_size" || changes[1].Before != 18.0 || changes[1].After != 50.0 {
		t.Fatalf("history must show the default as the value before: %+v", changes)
	}
	switched, _, err := ApplyConfigChanges(tuned, map[string]any{"clustering_method": "hdbscan", "min_cluster_size": 60.0})
	if err != nil || switched.ClusteringMethod != "hdbscan" || switched.MinClusterSize != 60 || switched.ValleyCarve.MinTopicSize != 50 {
		t.Fatalf("switching to hdbscan must keep valley_carve values: %+v %v", switched, err)
	}
	back, _, err := ApplyConfigChanges(switched, map[string]any{"clustering_method": "valley_carve"})
	if err != nil || back.MinClusterSize != 60 || back.ValleyCarve.MinTopicSize != 50 || back.ValleyCarve.GraphMode != "mutual_snn" {
		t.Fatalf("switching back must keep both methods' values: %+v %v", back, err)
	}
	for name, change := range map[string]map[string]any{
		"below range":    {"valley_carve.min_topic_size": 1.0},
		"fractional":     {"valley_carve.k": 20.5},
		"above range":    {"valley_carve.lexical_weight": 1.5},
		"unknown mode":   {"valley_carve.graph_mode": "dense"},
		"unknown key":    {"valley_carve.min_cluster_size": 10.0},
		"number as text": {"valley_carve.k": "20"},
	} {
		var validation *ValidationError
		if _, _, err := ApplyConfigChanges(start, change); !errors.As(err, &validation) {
			t.Errorf("%s: expected ValidationError, got %v", name, err)
		}
	}
}
