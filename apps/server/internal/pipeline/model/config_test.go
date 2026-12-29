package model

import (
	"encoding/json"
	"errors"
	"reflect"
	"strings"
	"testing"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// deployDefaults mirrors the parameters a fresh deployment stores (deploy/compose.yaml seeds the last three).
func deployDefaults() ProcessingParameters {
	parameters := DefaultProcessingParameters()
	parameters.EmbeddingProfile, parameters.ComposeRecipe, parameters.KeywordReviewMode = "e5-large", "v3", "LLM_ASSISTED"
	return parameters
}

// TestAnalysisAndDataOverrides validates the execution modes and BSON-compatible source selections.
func TestAnalysisAndDataOverrides(t *testing.T) {
	t.Parallel()
	for _, mode := range []string{"none", "full"} {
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
		"unknown mode": {"analysis_mode": "topics_only"}, "null mode": {"analysis_mode": nil},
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

// TestBacktestSnapshotBSONRoundtrip preserves the frozen nested parameters and configuration provenance in MongoDB shapes.
func TestBacktestSnapshotBSONRoundtrip(t *testing.T) {
	t.Parallel()
	parameters, applied, err := ApplyConfigChanges(deployDefaults(), map[string]any{"analysis_mode": "none", "data_sources": []string{"threads", "news"}, "trend.open_min_posts": 50.0})
	if err != nil {
		t.Fatal(err)
	}
	series := BacktestSeries{ID: "snapshot", Parameters: &parameters, ConfigRevision: 9, Overrides: applied,
		Models: &LanguageModels{DecisionProvider: "openai", DecisionModel: "gpt-6-luna", ResponseProvider: "openai", ResponseModel: "gpt-6-luna"}}
	data, err := bson.Marshal(series)
	if err != nil {
		t.Fatal(err)
	}
	var stored BacktestSeries
	if err := bson.Unmarshal(data, &stored); err != nil {
		t.Fatal(err)
	}
	if stored.ConfigRevision != 9 || !reflect.DeepEqual(stored.Parameters, series.Parameters) || !reflect.DeepEqual(stored.Models, series.Models) ||
		len(stored.Overrides) != 3 || stored.Overrides[1].Key != "data_sources" {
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
	snapshot.Trend.OpenMinPosts = 99
	snapshot.DataSources[0] = "threads"
	if original.Trend.OpenMinPosts != 40 || original.DataSources[0] != "news" {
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

// TestDeployDefaultsAreValid re-applies every current value, which must pass validation and change nothing, and
// checks that the form can edit every parameter the worker reads.
func TestDeployDefaultsAreValid(t *testing.T) {
	t.Parallel()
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
	if err != nil || len(changes) != 0 || !reflect.DeepEqual(next.Trend, deployDefaults().Trend) || !reflect.DeepEqual(next.Matching, deployDefaults().Matching) {
		t.Fatalf("defaults must be valid and unchanged: %v %+v", err, changes)
	}
	encoded, err := parametersMap(deployDefaults())
	if err != nil {
		t.Fatal(err)
	}
	var walk func(prefix string, values map[string]any)
	walk = func(prefix string, values map[string]any) {
		for key, value := range values {
			if nested, ok := value.(map[string]any); ok {
				walk(prefix+key+".", nested)
			} else if _, known := configField(prefix + key); !known {
				t.Errorf("%s%s is sent to the worker but cannot be edited", prefix, key)
			}
		}
	}
	walk("", encoded)
}

// TestApplyConfigChanges covers changes, nested keys, untouched fields and every rejection.
func TestApplyConfigChanges(t *testing.T) {
	t.Parallel()
	start := deployDefaults()
	next, changes, err := ApplyConfigChanges(start, map[string]any{"trend.open_min_posts": 60.0, "min_cluster_size": 120.0, "matching.llm_min_probability": 0.8, "seed": 42.0})
	if err != nil {
		t.Fatal(err)
	}
	if next.Trend.OpenMinPosts != 60 || next.MinClusterSize != 120 || next.Matching.LLMMinProbability != 0.8 || next.Trend.OpenMinChannels != 10 {
		t.Fatalf("unexpected parameters %+v", next)
	}
	if len(changes) != 3 || changes[0].Key != "matching.llm_min_probability" || changes[2].Key != "trend.open_min_posts" || changes[2].Before != 40.0 || changes[2].After != 60.0 {
		t.Fatalf("unexpected changes %+v", changes)
	}
	if start.Trend.OpenMinPosts != 40 {
		t.Fatal("the input parameters must not be modified")
	}
	for name, change := range map[string]map[string]any{
		"unknown key":   {"score.n_star": 5.0},
		"retired key":   {"detection.z_threshold": 6.0},
		"out of range":  {"matching.llm_min_probability": 0.5},
		"not integer":   {"min_cluster_size": 10.5},
		"not a number":  {"min_samples": "5"},
		"unknown enum":  {"reduction": "tsne"},
		"enum not text": {"burst_mode": 2.0},
	} {
		var validation *ValidationError
		if _, _, err := ApplyConfigChanges(deployDefaults(), change); !errors.As(err, &validation) {
			t.Errorf("%s: expected ValidationError, got %v", name, err)
		}
	}
}

// TestCrossFieldRules refuses combinations the worker would reject when the next run starts, at their exact limits.
func TestCrossFieldRules(t *testing.T) {
	t.Parallel()
	for name, test := range map[string]struct {
		change map[string]any
		field  string
	}{
		"window covers the baseline":        {map[string]any{"cluster_window_hours": 168.0}, ""},
		"window one hour short":             {map[string]any{"cluster_window_hours": 167.0}, "cluster_window_hours"},
		"shorter baselines, shorter window": {map[string]any{"cluster_window_hours": 48.0, "trend.growth_baseline_days": 1.0, "trend.outage_baseline_days": 1.0}, ""},
		"close just below the lowest open":  {map[string]any{"trend.close_below_posts": 29.0}, ""},
		"close at the lowest open":          {map[string]any{"trend.close_below_posts": 30.0}, "trend.close_below_posts"},
		"outage threshold at the normal":    {map[string]any{"trend.outage_min_open_posts": 40.0}, ""},
		"outage threshold above the normal": {map[string]any{"trend.outage_min_open_posts": 41.0}, "trend.outage_min_open_posts"},
	} {
		_, _, err := ApplyConfigChanges(deployDefaults(), test.change)
		var validation *ValidationError
		if test.field == "" && err != nil || test.field != "" && (!errors.As(err, &validation) || validation.Field != test.field) {
			t.Errorf("%s: err = %v, want field %q", name, err, test.field)
		}
	}
}

// TestUpgradeRetiredParameters keeps choices that still mean the same and replaces every retired threshold.
func TestUpgradeRetiredParameters(t *testing.T) {
	t.Parallel()
	stored, err := bson.Marshal(bson.M{"min_cluster_size": 30, "cluster_window_hours": 720, "clustering_method": "valley_carve", "analysis_mode": "topics_only",
		"data_sources": bson.A{"news", "threads"}, "discovery_scope": "seed_only", "embedding_profile": "e5-large", "compose_recipe": "v3",
		"keyword_review_mode": "LLM_ASSISTED", "detection": bson.M{"z_threshold": 6}, "lifecycle": bson.M{"mode": "v2"}})
	if err != nil {
		t.Fatal(err)
	}
	var old ProcessingParameters
	if err := bson.Unmarshal(stored, &old); err != nil || !old.IsRetired() {
		t.Fatalf("old snapshot: retired=%v err=%v", old.IsRetired(), err)
	}
	next := UpgradeRetiredParameters(old, DefaultProcessingParameters())
	want := deployDefaults()
	want.DataSources, want.DiscoveryScope = []string{"news", "threads"}, "seed_only"
	if next.IsRetired() || !reflect.DeepEqual(next, want) {
		t.Fatalf("upgraded = %+v", next)
	}
	old.AnalysisMode = "none"
	if UpgradeRetiredParameters(old, DefaultProcessingParameters()).AnalysisMode != "none" {
		t.Fatal("a configuration without the LLM must stay without it")
	}
}

// TestWorkerInputMatchesTheClosedSchema sends every threshold and omits only what the worker defaults itself.
func TestWorkerInputMatchesTheClosedSchema(t *testing.T) {
	t.Parallel()
	encoded, err := json.Marshal(DefaultProcessingParameters())
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{`"query_relevance_min":0.21`, `"min_cluster_size":100`, `"llm_min_probability":0.7`, `"open_min_posts":40`, `"burst_mode":"off"`,
		`"pair_min_similarity":0.7`, `"merge_same_names":"on"`, `"name_min_probability":0.7`, `"sticky_min_cluster_share":0.5`, `"sticky_min_probability":0.4`,
		`"facets":{"enabled":"on","min_topic_posts":200,"max_facets":8,"max_other_share":0.2,"posts_per_call":20,"min_facet_posts":10}`,
		`"writing":{"topic_effort":"none","facet_effort":"none"}`, `"documents":{"channel_history_posts":500,"mongo_wait_minutes":10}`} {
		if !strings.Contains(string(encoded), want) {
			t.Errorf("missing %s: %s", want, encoded)
		}
	}
	old := DefaultProcessingParameters()
	old.Review, old.Trend.EmergingRuns = ReviewParameters{}, 0
	old.Matching.RegroupLeftovers, old.Matching.RegroupMinClusterSize = "", 0
	old.Matching.StickyMinClusterShare, old.Matching.StickyMinProbability, old.Facets = 0, 0, FacetParameters{}
	old.Writing, old.Documents = WritingParameters{}, DocumentParameters{}
	if encoded, err := json.Marshal(old); err != nil || strings.Contains(string(encoded), "review\":") || strings.Contains(string(encoded), "emerging") ||
		strings.Contains(string(encoded), "regroup") || strings.Contains(string(encoded), "sticky") || strings.Contains(string(encoded), "facets") || strings.Contains(string(encoded), "writing") || strings.Contains(string(encoded), "documents") {
		t.Errorf("rules missing in an old snapshot are left to the worker: %s, %v", encoded, err)
	}
	earlier := DefaultProcessingParameters()
	earlier.Review.MergeSameNames, earlier.Review.NameMinProbability = "", 0
	if encoded, err := json.Marshal(earlier); err != nil || strings.Contains(string(encoded), "name_min") || strings.Contains(string(encoded), "same_names") {
		t.Errorf("name rules missing in an old snapshot are left to the worker: %s, %v", encoded, err)
	}
	if earlier.WithReviewDefaults(DefaultProcessingParameters()).Review != DefaultProcessingParameters().Review {
		t.Error("name rules added later must be filled for the form")
	}
	for _, unset := range []string{"topic_namespace", "embedding_profile", "compose_recipe", "data_sources"} {
		if strings.Contains(string(encoded), unset) {
			t.Errorf("unset %s must be omitted: %s", unset, encoded)
		}
	}
}
