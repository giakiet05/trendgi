package pipelinehttp

import (
	"testing"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/pipeline/model"
)

// TestRunResponseShowsStoredSteps renders a run created before DISCOVER_TOPICS was
// retired with its stored steps and attempts, in stored order.
func TestRunResponseShowsStoredSteps(t *testing.T) {
	at := time.Date(2026, 11, 1, 8, 0, 0, 0, time.UTC)
	run := model.PipelineRun{ID: runID, CommandID: commandID, Kind: model.KindIngest, Status: model.RunCompleted, RequestedAt: at,
		Parameters: &model.ProcessingParameters{}, Steps: []model.Step{
			{Name: model.StepSealInput, Stage: model.StagePreprocessing, Status: model.StepCompleted},
			{Name: "INGEST", Stage: model.StagePreprocessing, Status: model.StepCompleted},
			{Name: model.StepBuildDocuments, Stage: model.StagePreprocessing, Status: model.StepCompleted},
			{Name: model.StepEmbedDocuments, Stage: model.StageProcessing, Status: model.StepCompleted},
			{Name: "DISCOVER_TOPICS", Stage: model.StageProcessing, Status: model.StepCompleted, Attempts: []model.Attempt{
				{Number: 1, JobID: "job-1", Status: model.StepFailed, Error: &model.RunError{Code: "STEP_FAILED"}},
				{Number: 2, JobID: "job-2", Status: model.StepCompleted, Counts: map[string]int64{"topics": 4}},
			}},
			{Name: model.StepUpdateTrends, Stage: model.StageProcessing},
		}}
	response := NewRunResponse(run)
	if len(response.Stages) != 2 || response.Stages[0].Name != model.StagePreprocessing || response.Stages[1].Name != model.StageProcessing {
		t.Fatalf("stages = %+v", response.Stages)
	}
	if response.Parameters != nil {
		t.Fatalf("parameters of the retired rules must not be shown as current ones: %+v", response.Parameters)
	}
	names := func(stage StageResponse) []model.StepName {
		out := []model.StepName{}
		for _, step := range stage.Steps {
			out = append(out, step.Name)
		}
		return out
	}
	if got := names(response.Stages[0]); len(got) != 3 || got[1] != "INGEST" {
		t.Fatalf("preprocessing = %v", got)
	}
	processing := response.Stages[1].Steps
	if got := names(response.Stages[1]); len(got) != 3 || got[0] != model.StepEmbedDocuments || got[1] != "DISCOVER_TOPICS" || got[2] != model.StepUpdateTrends {
		t.Fatalf("processing = %v", got)
	}
	discover := processing[1]
	if len(discover.Attempts) != 2 || discover.Attempts[0].Error == nil || discover.Attempts[1].Counts["topics"] != 4 {
		t.Fatalf("attempts = %+v", discover.Attempts)
	}
	if processing[2].Status != model.StepPending || processing[2].Attempts == nil {
		t.Fatalf("unset status must read PENDING with empty attempts: %+v", processing[2])
	}
}

// TestRunResponseKeepsEmptyProcessingStage shows the Processing stage of a run
// created while Processing was disabled as present but empty.
func TestRunResponseKeepsEmptyProcessingStage(t *testing.T) {
	run := model.NewRun(runID, commandID, model.KindReprocess, nil, nil, nil, time.Date(2026, 11, 12, 8, 0, 0, 0, time.UTC))
	response := NewRunResponse(run)
	if len(response.Stages) != 2 || len(response.Stages[0].Steps) != 3 || response.Stages[1].Steps == nil || len(response.Stages[1].Steps) != 0 {
		t.Fatalf("stages = %+v", response.Stages)
	}
}
