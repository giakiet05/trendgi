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
