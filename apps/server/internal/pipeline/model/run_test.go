package model

import (
	"encoding/json"
	"slices"
	"strings"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
)

// TestProcessingParametersOmitUnsetQueryGate keeps the worker input unchanged when the query gate is off,
// so a worker that predates the field still accepts the snapshot.
func TestProcessingParametersOmitUnsetQueryGate(t *testing.T) {
	params := ProcessingParameters{MinClusterSize: 200, TopicMatchThreshold: 0.75}
	encoded, err := json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if strings.Contains(string(encoded), "query_relevance_min") {
		t.Fatalf("unset gate must be omitted: %s", encoded)
	}
	stored, err := bson.Marshal(params)
	if err != nil {
		t.Fatalf("marshal bson: %v", err)
	}
	if _, lookupErr := bson.Raw(stored).LookupErr("query_relevance_min"); lookupErr == nil {
		t.Fatalf("unset gate must be omitted from the stored snapshot")
	}

	threshold := 0.21
	params.QueryRelevanceMin = &threshold
	encoded, err = json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if !strings.Contains(string(encoded), `"query_relevance_min":0.21`) {
		t.Fatalf("set gate must be sent: %s", encoded)
	}
}

// TestProcessingParametersTopicMatchMode omits the match mode when unset, so a worker that predates
// it keeps matching by centroid, and sends it once configured.
func TestProcessingParametersTopicMatchMode(t *testing.T) {
	params := ProcessingParameters{TopicMatchThreshold: 0.75}
	encoded, err := json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if strings.Contains(string(encoded), "topic_match_mode") || strings.Contains(string(encoded), "topic_match_min_overlap") {
		t.Fatalf("unset match mode must be omitted: %s", encoded)
	}
	params.TopicMatchMode, params.TopicMatchMinOverlap = "shared_items", 0.3
	encoded, err = json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	if !strings.Contains(string(encoded), `"topic_match_mode":"shared_items"`) ||
		!strings.Contains(string(encoded), `"topic_match_min_overlap":0.3`) {
		t.Fatalf("match mode must be sent: %s", encoded)
	}
}

// TestLifecycleParametersV2 omits the v2 fields when unset, so old snapshots keep their shape and a worker that
// predates lifecycle v2 accepts them, sends them once configured, and still decodes a stored v1 snapshot.
func TestLifecycleParametersV2(t *testing.T) {
	params := LifecycleParameters{MinItemsEnoughData: 10, ChangeRatio: 1.5}
	encoded, err := json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	for _, key := range []string{"mode", "dip_ratio", "rise_ratio", "end_factor", "end_peak_fraction", "candidate_max_hours", "revive_days"} {
		if strings.Contains(string(encoded), `"`+key+`"`) {
			t.Fatalf("unset %s must be omitted: %s", key, encoded)
		}
	}
	params.Mode, params.DipRatio, params.RiseRatio, params.EndFactor = "v2", 0.67, 1.5, 2
	params.EndPeakFraction, params.CandidateMaxHours, params.ReviveDays = 0.15, 24, 7
	encoded, err = json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	for _, want := range []string{`"mode":"v2"`, `"dip_ratio":0.67`, `"rise_ratio":1.5`, `"end_factor":2`,
		`"end_peak_fraction":0.15`, `"candidate_max_hours":24`, `"revive_days":7`} {
		if !strings.Contains(string(encoded), want) {
			t.Fatalf("missing %s: %s", want, encoded)
		}
	}

	legacy, err := bson.Marshal(bson.M{"min_items_enough_data": 10, "min_channels_spread": 3, "change_ratio": 1.5,
		"stable_observations": 3, "falling_windows_to_end": 2})
	if err != nil {
		t.Fatalf("marshal legacy: %v", err)
	}
	var decoded LifecycleParameters
	if err := bson.Unmarshal(legacy, &decoded); err != nil {
		t.Fatalf("decode legacy snapshot: %v", err)
	}
	if decoded.Mode != "" || decoded.ReviveDays != 0 || decoded.StableObservations != 3 {
		t.Fatalf("legacy = %+v", decoded)
	}
}

// TestDefinitionStepsAndStages checks every kind's step order and that every
// Processing-stage step is classified as Processing (it receives evaluated_at, not offsets).
func TestDefinitionStepsAndStages(t *testing.T) {
	processing := []StepName{StepSelectDocuments, StepEmbedDocuments, StepFilterOffQuery, StepClusterDocuments,
		StepMatchTopics, StepAnalyzeTopics, StepEvaluateTrends, StepAnalyzeTrends}
	for kind, preprocessing := range map[Kind][]StepName{
		KindIngest:    {StepSealInput, StepStoreObservations, StepExtractOcr, StepBuildDocuments},
		KindReprocess: {StepSealInput, StepExtractOcr, StepBuildDocuments},
		KindEvaluate:  {StepSealInput},
	} {
		stages := Definition(kind, true)
		if len(stages) != 2 || !slices.Equal(stages[0].Steps, preprocessing) || !slices.Equal(stages[1].Steps, processing) {
			t.Fatalf("%s definition = %+v", kind, stages)
		}
		for _, step := range stages[0].Steps {
			if step.IsProcessing() {
				t.Fatalf("%s must not be a Processing step", step)
			}
		}
		for _, step := range stages[1].Steps {
			if !step.IsProcessing() {
				t.Fatalf("%s must be a Processing step", step)
			}
		}
		if disabled := Definition(kind, false); len(disabled[1].Steps) != 0 {
			t.Fatalf("%s disabled processing = %v", kind, disabled[1].Steps)
		}
	}
	// Mutating one definition must not leak into the next.
	Definition(KindIngest, true)[1].Steps[0] = "MUTATED"
	if Definition(KindIngest, true)[1].Steps[0] != StepSelectDocuments {
		t.Fatal("definition shares its processing slice")
	}
	if StepName("DISCOVER_TOPICS").IsProcessing() {
		t.Fatal("retired steps are not Processing steps")
	}
}

// TestRetiredStep reports only an unfinished step absent from the run's definition.
func TestRetiredStep(t *testing.T) {
	params := &ProcessingParameters{}
	run := NewRun("run", "command", KindEvaluate, nil, nil, params, time.Time{})
	if run.RetiredStep() != nil {
		t.Fatal("a fresh run has no retired step")
	}
	run.Steps[0].Status, run.Steps[1].Status = StepCompleted, StepCompleted
	run.Steps[2].Name = "DISCOVER_TOPICS"
	if step := run.RetiredStep(); step == nil || step.Name != "DISCOVER_TOPICS" {
		t.Fatalf("retired = %+v", step)
	}
	for i := range run.Steps {
		run.Steps[i].Status = StepCompleted
	}
	if run.RetiredStep() != nil {
		t.Fatal("a completed run has no current step")
	}
}

// TestProcessingParametersSplitJoin omits the v0.7 round 3 settings when unset, so a worker that predates them
// accepts the snapshot, and sends them once configured.
func TestProcessingParametersSplitJoin(t *testing.T) {
	params := ProcessingParameters{TopicMatchThreshold: 0.75, Detection: &DetectionParameters{ZThreshold: 6}}
	encoded, err := json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	for _, key := range []string{"topic_join_min_overlap", "topic_join_min_cos", "general_end_analyses", "topic_guard_min_items", "topic_guard_min_share", "topic_guard_trend_min_items"} {
		if strings.Contains(string(encoded), key) {
			t.Fatalf("unset %s must be omitted: %s", key, encoded)
		}
	}
	cos := 0.5
	overlap := 0.5
	params.TopicJoinMinOverlap, params.TopicJoinMinCos, params.Detection.GeneralEndAnalyses = &overlap, &cos, 2
	guardItems, guardShare := int64(30), 0.3
	guardTrend := int64(10)
	params.TopicGuardMinItems, params.TopicGuardMinShare, params.TopicGuardTrendMinItems = &guardItems, &guardShare, &guardTrend
	encoded, err = json.Marshal(params)
	if err != nil {
		t.Fatalf("marshal json: %v", err)
	}
	for _, want := range []string{`"topic_join_min_overlap":0.5`, `"topic_join_min_cos":0.5`, `"general_end_analyses":2`,
		`"topic_guard_min_items":30`, `"topic_guard_min_share":0.3`, `"topic_guard_trend_min_items":10`} {
		if !strings.Contains(string(encoded), want) {
			t.Fatalf("missing %s: %s", want, encoded)
		}
	}
}
