package config

import (
	"strings"
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// processingEnv returns a complete enabled Processing environment.
func processingEnv() map[string]string {
	return map[string]string{
		"PROCESSING_ENABLED": "true", "PROCESSING_MAX_ITEM_AGE": "720h", "PROCESSING_CLUSTER_WINDOW": "168h",
		"PROCESSING_TREND_WINDOW": "6h", "PROCESSING_BASELINE_WINDOWS": "12", "PROCESSING_MIN_CLUSTER_SIZE": "30",
		"PROCESSING_MIN_SAMPLES": "2", "PROCESSING_UMAP_NEIGHBORS": "10", "PROCESSING_UMAP_COMPONENTS": "5", "PROCESSING_SEED": "42",
		"PROCESSING_TOPIC_MATCH_THRESHOLD": "0.75", "PROCESSING_TOPIC_MATCH_MODE": "shared_items",
		"PROCESSING_TOPIC_MATCH_MIN_OVERLAP": "0.3", "PROCESSING_MIN_ITEMS_ENOUGH_DATA": "10", "PROCESSING_MIN_CHANNELS_SPREAD": "3",
		"PROCESSING_CHANGE_RATIO": "1.5", "PROCESSING_STABLE_OBSERVATIONS": "3", "PROCESSING_FALLING_WINDOWS_TO_END": "2",
		"PROCESSING_LIFECYCLE_MODE": "v2", "PROCESSING_LIFECYCLE_DIP_RATIO": "0.67", "PROCESSING_LIFECYCLE_RISE_RATIO": "1.5",
		"PROCESSING_LIFECYCLE_END_FACTOR": "2", "PROCESSING_LIFECYCLE_END_PEAK_FRACTION": "0.15",
		"PROCESSING_LIFECYCLE_CANDIDATE_MAX_HOURS": "24", "PROCESSING_LIFECYCLE_REVIVE_DAYS": "7",
		"PROCESSING_DETECTION_Z_THRESHOLD": "3", "PROCESSING_DETECTION_MIN_ITEMS": "10", "PROCESSING_DETECTION_MIN_CHANNELS": "3",
		"PROCESSING_DETECTION_BASELINE_DAYS": "3", "PROCESSING_DETECTION_MIN_BASELINE_TOTAL": "50", "PROCESSING_DETECTION_BASELINE_MODE": "share",
		"PROCESSING_DETECTION_GENERAL_SCOPE": "raise", "PROCESSING_DETECTION_GENERAL_Z_THRESHOLD": "10",
	}
}

func lookupFrom(values map[string]string) lookupFunc {
	return func(key string) (string, bool) { value, ok := values[key]; return value, ok }
}

func TestProcessingDisabledByDefault(t *testing.T) {
	cfg, err := loadProcessing(lookupFrom(map[string]string{}))
	if err != nil || cfg.Enabled {
		t.Fatalf("cfg = %+v err = %v", cfg, err)
	}
}

func TestProcessingLoadsExplicitValues(t *testing.T) {
	env := processingEnv()
	env["PROCESSING_COVERAGE_START"] = "2026-10-01T00:00:00+07:00"
	env["PROCESSING_SCORE_N_STAR"], env["PROCESSING_SCORE_W_B"], env["PROCESSING_SCORE_W_V"], env["PROCESSING_SCORE_W_S"] = "10", "0.4", "0.3", "0.3"
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if !cfg.Enabled || cfg.TrendWindow != 6*time.Hour || cfg.BaselineWindows != 12 || cfg.TopicMatchThreshold != 0.75 ||
		cfg.TopicMatchMode != "shared_items" || cfg.TopicMatchMinOverlap != 0.3 {
		t.Fatalf("cfg = %+v", cfg)
	}
	if cfg.CoverageStart == nil || !cfg.CoverageStart.Equal(time.Date(2026, 9, 30, 17, 0, 0, 0, time.UTC)) {
		t.Fatalf("coverage = %v", cfg.CoverageStart)
	}
	if _, ok := cfg.Score["k_b"]; ok || cfg.Score["n_star"] != 10 {
		t.Fatalf("score = %v", cfg.Score)
	}
	if cfg.QueryRelevanceMin != nil {
		t.Fatalf("query relevance gate must be off when unset: %v", *cfg.QueryRelevanceMin)
	}
	if cfg.TopicJoinMinOverlap != nil || cfg.TopicJoinMinCos != nil || cfg.Detection.GeneralEndAnalyses != 0 || cfg.TopicGuardMinItems != nil || cfg.TopicGuardMinShare != nil || cfg.TopicGuardTrendMinItems != nil {
		t.Fatalf("split join and GENERAL streak must be unset by default: %+v", cfg)
	}
	want := DetectionConfig{ZThreshold: 3, MinItems: 10, MinChannels: 3, BaselineDays: 3, MinBaselineTotal: 50, BaselineMode: "share",
		GeneralScope: "raise", GeneralZThreshold: 10, ContainerRule: "latest", ContainerMinProbability: 0.7, ContainerMinStreak: 2}
	if cfg.Detection != want {
		t.Fatalf("detection = %+v", cfg.Detection)
	}
	wantLifecycle := LifecycleV2Config{Mode: "v2", DipRatio: 0.67, RiseRatio: 1.5, EndFactor: 2, EndPeakFraction: 0.15,
		CandidateMaxHours: 24, ReviveDays: 7}
	if cfg.LifecycleV2 != wantLifecycle {
		t.Fatalf("lifecycle = %+v", cfg.LifecycleV2)
	}
}

func TestProcessingLoadsQueryRelevanceGate(t *testing.T) {
	env := processingEnv()
	env["PROCESSING_QUERY_RELEVANCE_MIN"] = "-0.25"
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.QueryRelevanceMin == nil || *cfg.QueryRelevanceMin != -0.25 {
		t.Fatalf("query relevance = %v", cfg.QueryRelevanceMin)
	}
}

// TestProcessingLoadsSourceShareCap reads the per-source share cap (ADR-0045) and leaves it nil when unset.
func TestProcessingLoadsSourceShareCap(t *testing.T) {
	env := processingEnv()
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.SourceMaxShare != nil {
		t.Fatalf("unset cap = %v", *cfg.SourceMaxShare)
	}
	env["PROCESSING_SOURCE_MAX_SHARE"] = "0.5"
	if cfg, err = loadProcessing(lookupFrom(env)); err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.SourceMaxShare == nil || *cfg.SourceMaxShare != 0.5 {
		t.Fatalf("source share cap = %v", cfg.SourceMaxShare)
	}
}

func TestProcessingRejectsInvalidValues(t *testing.T) {
	cases := map[string]map[string]string{
		"missing":                {"PROCESSING_TREND_WINDOW": ""},
		"partial hours":          {"PROCESSING_TREND_WINDOW": "90m"},
		"cluster too long":       {"PROCESSING_CLUSTER_WINDOW": "800h"},
		"baseline too big":       {"PROCESSING_BASELINE_WINDOWS": "40"},
		"threshold":              {"PROCESSING_TOPIC_MATCH_THRESHOLD": "1.5"},
		"match mode":             {"PROCESSING_TOPIC_MATCH_MODE": "nearest"},
		"missing match mode":     {"PROCESSING_TOPIC_MATCH_MODE": ""},
		"min overlap":            {"PROCESSING_TOPIC_MATCH_MIN_OVERLAP": "0"},
		"change ratio":           {"PROCESSING_CHANGE_RATIO": "1"},
		"weights":                {"PROCESSING_SCORE_W_B": "0.5", "PROCESSING_SCORE_W_V": "0.5", "PROCESSING_SCORE_W_S": "0.5"},
		"rho":                    {"PROCESSING_SCORE_RHO": "2"},
		"coverage":               {"PROCESSING_COVERAGE_START": "yesterday"},
		"relevance range":        {"PROCESSING_QUERY_RELEVANCE_MIN": "1.5"},
		"relevance text":         {"PROCESSING_QUERY_RELEVANCE_MIN": "high"},
		"source share low":       {"PROCESSING_SOURCE_MAX_SHARE": "0.1"},
		"source share high":      {"PROCESSING_SOURCE_MAX_SHARE": "1.5"},
		"source share text":      {"PROCESSING_SOURCE_MAX_SHARE": "half"},
		"detection z":            {"PROCESSING_DETECTION_Z_THRESHOLD": "0"},
		"detection mode":         {"PROCESSING_DETECTION_BASELINE_MODE": "hourly"},
		"detection days":         {"PROCESSING_DETECTION_BASELINE_DAYS": "7"},
		"detection base total":   {"PROCESSING_DETECTION_MIN_BASELINE_TOTAL": "0"},
		"general scope":          {"PROCESSING_DETECTION_GENERAL_SCOPE": "ignore"},
		"general z":              {"PROCESSING_DETECTION_GENERAL_Z_THRESHOLD": "0"},
		"missing general scope":  {"PROCESSING_DETECTION_GENERAL_SCOPE": ""},
		"window not daily":       {"PROCESSING_TREND_WINDOW": "5h", "PROCESSING_BASELINE_WINDOWS": "4"},
		"missing detection":      {"PROCESSING_DETECTION_MIN_ITEMS": ""},
		"lifecycle mode":         {"PROCESSING_LIFECYCLE_MODE": "v3"},
		"missing lifecycle mode": {"PROCESSING_LIFECYCLE_MODE": ""},
		"dip ratio":              {"PROCESSING_LIFECYCLE_DIP_RATIO": "1.2"},
		"rise ratio":             {"PROCESSING_LIFECYCLE_RISE_RATIO": "1"},
		"end factor":             {"PROCESSING_LIFECYCLE_END_FACTOR": "0"},
		"end peak fraction":      {"PROCESSING_LIFECYCLE_END_PEAK_FRACTION": "0"},
		"candidate max hours":    {"PROCESSING_LIFECYCLE_CANDIDATE_MAX_HOURS": "0"},
		"revive days":            {"PROCESSING_LIFECYCLE_REVIVE_DAYS": "0"},
		"missing revive days":    {"PROCESSING_LIFECYCLE_REVIVE_DAYS": ""},
	}
	for name, changes := range cases {
		env := processingEnv()
		for key, value := range changes {
			env[key] = value
		}
		if _, err := loadProcessing(lookupFrom(env)); err == nil || !strings.Contains(err.Error(), "PROCESSING_") {
			t.Fatalf("%s: err = %v", name, err)
		}
	}
}

// TestIngestScheduleIsOptionalAndValidated seeds a disabled schedule unless an interval is set.
func TestIngestScheduleIsOptionalAndValidated(t *testing.T) {
	lookup := func(values map[string]string) lookupFunc {
		return func(key string) (string, bool) { value, ok := values[key]; return value, ok }
	}
	cfg, err := loadProcessor(lookup(map[string]string{}))
	if err != nil || cfg.IngestSchedule.Enabled || cfg.IngestSchedule.AnchorTime != "01:00" || cfg.IngestSchedule.IntervalMinutes != 360 {
		t.Fatalf("default schedule = %+v %v", cfg.IngestSchedule, err)
	}
	cfg, err = loadProcessor(lookup(map[string]string{"PIPELINE_INGEST_INTERVAL": "6h", "PIPELINE_INGEST_ANCHOR": "01:00"}))
	if err != nil || !cfg.IngestSchedule.Enabled || cfg.IngestSchedule.IntervalMinutes != 360 {
		t.Fatalf("enabled schedule = %+v %v", cfg.IngestSchedule, err)
	}
	for _, bad := range []map[string]string{{"PIPELINE_INGEST_INTERVAL": "often"}, {"PIPELINE_INGEST_INTERVAL": "6h", "PIPELINE_INGEST_ANCHOR": "1am"}} {
		if _, err := loadProcessor(lookup(bad)); err == nil {
			t.Fatalf("expected an error for %v", bad)
		}
	}
}

// TestProcessingLoadsSplitJoinAndGeneralStreak reads the optional v0.7 round 3 settings and rejects bad values.
func TestProcessingLoadsSplitJoinAndGeneralStreak(t *testing.T) {
	env := processingEnv()
	env["PROCESSING_TOPIC_JOIN_MIN_OVERLAP"], env["PROCESSING_TOPIC_JOIN_MIN_COS"] = "0.5", "0.5"
	env["PROCESSING_DETECTION_GENERAL_END_ANALYSES"] = "2"
	env["PROCESSING_TOPIC_GUARD_MIN_ITEMS"], env["PROCESSING_TOPIC_GUARD_MIN_SHARE"] = "30", "0.3"
	env["PROCESSING_TOPIC_GUARD_TREND_MIN_ITEMS"] = "10"
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.TopicJoinMinOverlap == nil || *cfg.TopicJoinMinOverlap != 0.5 || cfg.TopicJoinMinCos == nil || *cfg.TopicJoinMinCos != 0.5 || cfg.Detection.GeneralEndAnalyses != 2 {
		t.Fatalf("cfg = %+v", cfg)
	}
	if cfg.TopicGuardMinItems == nil || *cfg.TopicGuardMinItems != 30 || cfg.TopicGuardMinShare == nil || *cfg.TopicGuardMinShare != 0.3 {
		t.Fatalf("guard = %v %v", cfg.TopicGuardMinItems, cfg.TopicGuardMinShare)
	}
	if cfg.TopicGuardTrendMinItems == nil || *cfg.TopicGuardTrendMinItems != 10 {
		t.Fatalf("guard trend = %v", cfg.TopicGuardTrendMinItems)
	}
	for key, value := range map[string]string{"PROCESSING_TOPIC_JOIN_MIN_OVERLAP": "1.5", "PROCESSING_TOPIC_JOIN_MIN_COS": "x",
		"PROCESSING_DETECTION_GENERAL_END_ANALYSES": "0", "PROCESSING_TOPIC_GUARD_MIN_ITEMS": "-1", "PROCESSING_TOPIC_GUARD_MIN_SHARE": "0",
		"PROCESSING_TOPIC_GUARD_TREND_MIN_ITEMS": "5001"} {
		bad := processingEnv()
		bad[key] = value
		if _, err := loadProcessing(lookupFrom(bad)); err == nil || !strings.Contains(err.Error(), key) {
			t.Fatalf("%s=%s: err = %v", key, value, err)
		}
	}
}

// TestProcessingLoadsValleyCarveAndSmartMatch reads the ADR-0042 clustering and matching settings and rejects invalid values.
func TestProcessingLoadsValleyCarveAndSmartMatch(t *testing.T) {
	env := processingEnv()
	env["PROCESSING_CLUSTERING_METHOD"] = "valley_carve"
	env["PROCESSING_TOPIC_MATCH_MIN_TOPIC_SHARE"] = "0.25"
	env["PROCESSING_TOPIC_JOIN_MIN_LEX_COS"] = "0.30"
	env["PROCESSING_TOPIC_GUARD_DROP_REMNANT_BELOW"] = "15"
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.ClusteringMethod != "valley_carve" ||
		cfg.TopicMatchMinTopicShare == nil || *cfg.TopicMatchMinTopicShare != 0.25 ||
		cfg.TopicJoinMinLexCos == nil || *cfg.TopicJoinMinLexCos != 0.30 ||
		cfg.TopicGuardDropRemnantBelow == nil || *cfg.TopicGuardDropRemnantBelow != 15 {
		t.Fatalf("valley_carve cfg = %+v", cfg)
	}
	for key, value := range map[string]string{
		"PROCESSING_CLUSTERING_METHOD":              "kmeans",
		"PROCESSING_TOPIC_MATCH_MIN_TOPIC_SHARE":    "1.5",
		"PROCESSING_TOPIC_JOIN_MIN_LEX_COS":         "-0.1",
		"PROCESSING_TOPIC_GUARD_DROP_REMNANT_BELOW": "-5",
	} {
		bad := processingEnv()
		bad[key] = value
		if _, err := loadProcessing(lookupFrom(bad)); err == nil || !strings.Contains(err.Error(), key) {
			t.Fatalf("%s=%s: err = %v", key, value, err)
		}
	}
}

// TestProcessingLoadsValleyCarveParameters defaults every PROCESSING_VALLEY_CARVE_* variable to the worker value,
// reads set ones and names the variable of an invalid value (ADR-0048).
func TestProcessingLoadsValleyCarveParameters(t *testing.T) {
	cfg, err := loadProcessing(lookupFrom(processingEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.ValleyCarve != model.DefaultValleyCarveParameters() {
		t.Fatalf("unset variables must keep the defaults: %+v", cfg.ValleyCarve)
	}
	env := processingEnv()
	env["PROCESSING_VALLEY_CARVE_MIN_TOPIC_SIZE"] = "50"
	env["PROCESSING_VALLEY_CARVE_GRAPH_MODE"] = "mutual_snn"
	env["PROCESSING_VALLEY_CARVE_LEXICAL_WEIGHT"] = "0.4"
	cfg, err = loadProcessing(lookupFrom(env))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	want := model.DefaultValleyCarveParameters()
	want.MinTopicSize, want.GraphMode, want.LexicalWeight = 50, "mutual_snn", 0.4
	if cfg.ValleyCarve != want {
		t.Fatalf("valley_carve = %+v", cfg.ValleyCarve)
	}
	for _, bad := range [][2]string{
		{"PROCESSING_VALLEY_CARVE_MIN_TOPIC_SIZE", "1"},
		{"PROCESSING_VALLEY_CARVE_K", "20.5"},
		{"PROCESSING_VALLEY_CARVE_K", "twenty"},
		{"PROCESSING_VALLEY_CARVE_GRAPH_MODE", "dense"},
		{"PROCESSING_VALLEY_CARVE_MAX_DF", "0"},
		{"PROCESSING_VALLEY_CARVE_FRAGMENT_MIN_DUPLICATE_SHARE", "1.5"},
	} {
		env := processingEnv()
		env[bad[0]] = bad[1]
		if _, err := loadProcessing(lookupFrom(env)); err == nil || !strings.Contains(err.Error(), bad[0]) {
			t.Fatalf("%s=%s: err = %v", bad[0], bad[1], err)
		}
	}
	for _, f := range model.ValleyCarveFields {
		if name := ValleyCarveEnvName(f.Key); !strings.HasPrefix(name, "PROCESSING_VALLEY_CARVE_") || strings.ToUpper(name) != name {
			t.Fatalf("%s: env name %s", f.Key, name)
		}
	}
}

// TestProcessingLoadsContainerRule defaults the container rule of plan v0.8 V8 and rejects bad values.
func TestProcessingLoadsContainerRule(t *testing.T) {
	cfg, err := loadProcessing(lookupFrom(processingEnv()))
	if err != nil {
		t.Fatalf("load: %v", err)
	}
	if cfg.Detection.ContainerRule != "latest" || cfg.Detection.ContainerMinProbability != 0.7 || cfg.Detection.ContainerMinStreak != 2 {
		t.Fatalf("defaults = %+v", cfg.Detection)
	}
	env := processingEnv()
	env["PROCESSING_DETECTION_CONTAINER_RULE"], env["PROCESSING_DETECTION_CONTAINER_MIN_PROBABILITY"], env["PROCESSING_DETECTION_CONTAINER_MIN_STREAK"] = "confident", "0.8", "3"
	if cfg, err = loadProcessing(lookupFrom(env)); err != nil || cfg.Detection.ContainerRule != "confident" || cfg.Detection.ContainerMinProbability != 0.8 || cfg.Detection.ContainerMinStreak != 3 {
		t.Fatalf("cfg = %+v err = %v", cfg.Detection, err)
	}
	for key, value := range map[string]string{"PROCESSING_DETECTION_CONTAINER_RULE": "maybe", "PROCESSING_DETECTION_CONTAINER_MIN_PROBABILITY": "0.2",
		"PROCESSING_DETECTION_CONTAINER_MIN_STREAK": "0"} {
		bad := processingEnv()
		bad[key] = value
		if _, err := loadProcessing(lookupFrom(bad)); err == nil || !strings.Contains(err.Error(), key) {
			t.Fatalf("%s=%s: err = %v", key, value, err)
		}
	}
}

func TestExtendedScoreWeightsMustSumToOne(t *testing.T) {
	env := processingEnv()
	for key, value := range map[string]string{"PROCESSING_SCORE_W_B": "0.3", "PROCESSING_SCORE_W_V": "0.2", "PROCESSING_SCORE_W_S": "0.15",
		"PROCESSING_SCORE_W_C": "0.15", "PROCESSING_SCORE_W_E": "0.2", "PROCESSING_SCORE_K_E": "1"} {
		env[key] = value
	}
	cfg, err := loadProcessing(lookupFrom(env))
	if err != nil || cfg.Score["w_e"] != 0.2 || cfg.Score["k_e"] != 1 {
		t.Fatalf("cfg = %+v, err = %v", cfg.Score, err)
	}
	env["PROCESSING_SCORE_W_E"] = "0.3"
	if _, err := loadProcessing(lookupFrom(env)); err == nil {
		t.Fatal("five weights not summing to 1 must fail")
	}
}
